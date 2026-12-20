"""Local metering. Never store prompts, item IDs, responses or credentials."""

import math
import sqlite3
import tkinter as tk
from contextlib import closing
from datetime import datetime, timezone
from tkinter import messagebox, ttk

OUTPUT_LIMIT = 4000


class BudgetStop(ValueError):
    pass


def number(value):
    amount = float(value)
    if not math.isfinite(amount) or not 0 <= amount <= 1e9:
        raise ValueError("Use non-negative finite amounts.")
    return amount


def tokens(data):
    u = data.get("usage") or data.get("usageMetadata") or {}
    if not isinstance(u, dict):
        return None
    for a, b, extra in [
        ("total_input_tokens", "total_output_tokens", "total_thought_tokens"),
        ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount"),
        ("input_tokens", "output_tokens", None),
        ("prompt_tokens", "completion_tokens", None),
    ]:
        if a in u and (b in u or (extra and type(u.get(extra)) is int)):
            counts = (u[a], u.get(b, 0), u.get(extra) if u.get(extra) is not None else 0)
            if all(type(n) is int and n >= 0 for n in counts):
                return counts[0], counts[1] + counts[2]
    return None


class Meter:
    def __init__(self, folder, provider, model):
        self.path = folder / "zoa-usage.sqlite"
        self.key = (provider, model)
        self.spent = self.incoming = self.outgoing = self.missing = self.calls = 0
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS prices(
                    provider TEXT, model TEXT, input_rate REAL, output_rate REAL, budget REAL,
                    PRIMARY KEY(provider, model));
                CREATE TABLE IF NOT EXISTS requests(
                    utc TEXT, provider TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
                    estimate REAL, status TEXT);
            """)
            self.rates = db.execute(
                "SELECT input_rate,output_rate,budget FROM prices WHERE provider=? AND model=?",
                self.key,
            ).fetchone()

    def connect(self):
        return sqlite3.connect(self.path, isolation_level=None)

    def configure(self, incoming, outgoing, budget):
        rates = tuple(number(x) for x in (incoming, outgoing, budget))
        if rates[2] and not any(rates[:2]):
            raise ValueError("Set your token prices before enabling a budget.")
        with closing(self.connect()) as db:
            db.execute("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?)", (*self.key, *rates))
        self.rates = rates

    def price(self, i, o):
        return (self.rates[0] * i + self.rates[1] * o) / 1_000_000

    def check(self, prompt):
        if (
            self.rates
            and self.rates[2]
            and (
                self.missing
                or self.spent + self.price(len(prompt.encode()) + 128, OUTPUT_LIMIT)
                > self.rates[2]
            )
        ):
            raise BudgetStop(
                "Run paused before next request. Budget estimate exceeded or usage unknown."
            )

    def record(self, data, status):
        pair = (0, 0) if status == "rejected" else tokens(data)
        cost = None
        if pair is None:
            self.missing += 1
        else:
            self.incoming += pair[0]
            self.outgoing += pair[1]
            if self.rates:
                cost = self.price(*pair)
                self.spent += cost
        self.calls += 1
        with closing(self.connect()) as db:
            db.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    *self.key,
                    *(pair or (None, None)),
                    cost,
                    status,
                ),
            )

    def summary(self):
        price = f"${self.spent:.6f} estimated (known only)" if self.rates else "price not set"
        return f"API × {self.calls} · {self.incoming:,} in / {self.outgoing:,} out · {price} · {self.missing} unknown"

    def history(self):
        with closing(self.connect()) as db:
            return db.execute("""SELECT substr(utc,1,7), provider, model, COUNT(*),
                COALESCE(SUM(input_tokens),0),COALESCE(SUM(output_tokens),0),SUM(estimate),
                COUNT(*)-COUNT(estimate) FROM requests GROUP BY 1,2,3 ORDER BY 1 DESC""").fetchall()


def show_usage(root, meter):
    win = tk.Toplevel(root)
    win.title("ZOA  ·  API usage")
    win.transient(root)
    win.grab_set()
    frame = ttk.Frame(win, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Monthly API calls  /  UTC", font=("Segoe UI", 14, "bold")).pack(
        anchor="w"
    )
    columns = ("Month", "Provider", "Model", "Calls", "Input", "Output", "Known USD", "Unpriced")
    table = ttk.Treeview(frame, columns=columns, show="headings", height=9)
    scroll = ttk.Scrollbar(table, command=table.yview)
    scroll.pack(side="right", fill="y")
    table.configure(yscrollcommand=scroll.set)
    for name, width in zip(columns, (76, 90, 190, 52, 84, 84, 100, 72)):
        table.column(name, width=width, anchor="w")
        table.heading(name, text=name, anchor="w")
    for *row, cost, missing in meter.history():
        table.insert("", "end", values=(*row, "—" if cost is None else f"{cost:.6f}", missing))
    table.pack(fill="both", expand=True, pady=12)
    ttk.Label(
        frame, text="New runs  /  " + " · ".join(meter.key), font=("Segoe UI", 11, "bold")
    ).pack(anchor="w")
    bar = ttk.Frame(frame)
    bar.pack(fill="x", pady=10)
    fields = []
    for title, val in zip(
        ["Input $/1M", "Output $/1M", "Run budget $"], meter.rates or ("", "", "0")
    ):
        ttk.Label(bar, text=title).pack(side="left")
        entry = ttk.Entry(bar, width=10)
        entry.insert(0, str(val))
        entry.pack(side="left", padx=(6, 15))
        fields.append(entry)

    def save():
        try:
            meter.configure(*(entry.get() for entry in fields))
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("Usage", str(exc), parent=win)
            return
        win.destroy()

    ttk.Button(bar, text="Save", command=save).pack(side="right")
    ttk.Label(
        frame,
        text="Enter your model's USD rates. Estimates exclude tier and cache discounts. Zero disables the run budget.\nThe budget checks UTF-8 length plus 4,000 output tokens before each call. Actual invoices may differ.",
    ).pack(anchor="w")
