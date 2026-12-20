# ZOA (Zotero-Obsidian-AI Summary) v1.2.2

### v1.2.2 · Zotero 라이브러리와 모델 선택

왼쪽 **Zotero**에서 화살표를 누르면 폴더가 열리고, 이름을 누르면 선택하거나 해제할 수 있습니다. **Ctrl+F**로 검색하고 **Esc**로 필터를 지워도 선택은 유지됩니다. 이름 위에 마우스를 올리면 전체 경로를 볼 수 있습니다.

- 상위 폴더를 선택하면 하위 폴더의 논문도 포함됩니다. 여러 폴더에 속한 논문은 한 번만 처리합니다.
- **My Library** 또는 그룹 이름을 선택하면 해당 라이브러리의 미분류 논문도 포함됩니다. **All libraries**는 개인 및 그룹 라이브러리를 모두 포함합니다.
- **Settings → Google Gemini → Model Name**에서 **gemini-helium**을 선택할 수 있습니다. 기존 설정은 유지됩니다. 기존 Argon 설정은 Google의 전환 정책에 따라 Carbon으로 연결됩니다. 모델을 바꿀 때는 **API usage**에서 해당 모델의 단가와 예산을 확인하세요.

오른쪽에서 대상 범위와 저장 경로를 확인한 뒤 **Run summary**를 누릅니다. 진행 상황과 시간별 기록은 **Activity**에서 확인하세요.

![예시 자료로 본 ZOA 실행 화면](docs/workspace.png)

### v1.2.0 · 사용량과 예산

**API usage**에서 제공자·모델별 월간 요청 수와 입력·출력 토큰 사용량을 확인합니다. 집계 기준은 UTC입니다. 사용 중인 모델의 100만 토큰당 입력·출력 단가를 USD로 입력하세요. 실행 예산을 0으로 두면 예산 검사를 끕니다. 초기 설정에서는 단가가 비어 있으며 새 요청부터 단가가 적용됩니다.

- 요청 전 입력 UTF-8 바이트 수에 128을 더하고 출력을 4,000토큰으로 가정합니다. 추론 토큰, 캐시 할인, 장문 요금과 재시도에 따라 실제 청구액은 다를 수 있습니다.
- 예산을 설정한 상태에서 사용량을 확인할 수 없으면 후속 요청을 중단합니다. 로컬 `zoa-usage.sqlite`에는 단가, 사용량, 요청 상태, 추정 비용을 기록합니다. 논문 본문, 제목, 인증키는 저장하지 않습니다.
- `zoa_usage.py`와 `zoa.py`를 같은 폴더에 두고 `ZOA.bat` 또는 `python zoa.py`로 실행하세요.
- PDF는 80 MB 이내의 로컬 파일을 사용합니다. 복수 첨부는 초록으로 전환하고, 외부 파일명 대체 검색은 저자·연도·제목 순서가 일치할 때만 허용합니다. PDF의 일부만 사용하면 결과에 표시합니다.
- Zotero에 이미 등록된 AI 요약은 보존합니다. 로컬에서 덮어쓰기나 병합을 선택해도 기존 Zotero 요약은 교체하지 않습니다. 업로드 실패 시 로그를 확인하세요. 건너뛰기는 실패한 업로드를 다시 전송하지 않습니다.
- 요청별 출력 한도는 4,000토큰입니다. 사용량 없는 명시적인 요청 거부와 과금 여부가 불확실한 통신 실패를 구분합니다. API 사용량과 실제 비용은 제공자 화면에서도 확인하세요.

### v1.1 보호 기능

- 새 설정은 기존 노트를 기본적으로 건너뜁니다. 기존 설정은 유지됩니다. 같은 파일명을 쓰는 다른 문헌은 항목 키가 붙은 별도 파일에 저장합니다.
- 덮어쓰기와 병합 시 기존 문서를 보관소 출력 폴더의 `.zoa-backups`에 백업합니다. 덮어쓰기는 개인 메모까지 교체할 수 있으므로 메모가 있는 노트에는 건너뛰기 또는 병합을 사용하세요. 분석 중 변경된 파일은 저장을 중단합니다.
- 연결된 PDF를 우선 사용하며 파일명 대체 검색은 저자·연도와 제목 전체가 일치하는 단일 후보로 제한합니다. 불확실하면 초록을 사용합니다.
- 실행 시작 시 제공자와 API 키를 함께 고정합니다. 그룹 문헌은 개인 Zotero 계정에 업로드하지 않습니다. 기존 AI 요약 태그와 제목이 있는 자식 노트는 유지하고, 중복 확인이 실패하면 업로드를 보류합니다.
- 소스 실행은 `python zoa.py`, 로컬 회귀 테스트는 `python -m unittest discover -s tests -v`로 진행합니다. 기존 배포 파일은 갱신되지 않았습니다.

<p align="center" bgcolor="white">
<img width="2000" height="1990" alt="zoa icon github readme" src="https://github.com/user-attachments/assets/5d79fdfa-0dd3-4d62-88c2-be76b7e6da5b" />
</p>

Zotero, Obsidian, 그리고 다중 AI(Gemini, Claude, OpenAI, DeepSeek)를 연동하는 학술 논문 자동 요약 파이프라인입니다. 로컬 Zotero 라이브러리에서 논문 정보를 조회하고 PDF 본문을 추출하여, 선택한 AI 모델로 구조화된 요약 마크다운 문서를 생성한 후 Obsidian 보관소에 자동 저장합니다.

---

https://github.com/user-attachments/assets/fe30c80c-78e3-46b9-9714-18456d1b109a

---

## 준비물

| 준비물        | 용도                                                       |
| ------------- | ---------------------------------------------------------- |
| Zotero        | 학술 논문 라이브러리 관리 (`zotero.sqlite` 로컬 직접 조회) |
| Obsidian      | 요약 마크다운 문서 저장 및 관리                            |
| AI API Key    | 논문 요약 생성 — 최소 하나의 키 필요 (로컬 `.env`에만 저장되며 절대 유출되지 않음) |
| PDF 파일 폴더 | Zotero PDF 저장 폴더 (하위 폴더 포함 재귀 탐색)            |

---

## 설치 및 실행

아래 두 가지 방법 중 하나를 선택하여 ZOA를 설치하고 실행할 수 있습니다.

### 1. AI 코딩 에이전트 자동 설치 (Claude Code, Antigravity, Cursor 등)
1. **에이전트에 지시**: 사용 중인 AI 에이전트 채팅창에 본 저장소 링크를 주며 복제 및 구동을 명령합니다:
   > "https://github.com/idlhy0218/ZOA-zotero-obsidian-ai 이 프로젝트를 내 PC에 설치하고 실행해줘. `.env` 파일을 만들거나 API 키를 묻지 마. 설정은 앱이 실행된 후 GUI 마법사에서 내가 직접 입력할게."
2. **자동 구성**: 에이전트가 알아서 저장소 복제(Clone), 가상환경 구성 및 파이썬 패키지 설치를 마칩니다.
3. **GUI 설정**: 에이전트가 앱을 실행하면 나타나는 설정 마법사(Setup Wizard) 창에 API 키와 경로를 직접 입력하고 시작하시면 됩니다.

---

### 2. 직접 클론 및 수동 설치 (Python 3.9+ 환경)

1. **저장소 클론**:
   ```bash
   git clone https://github.com/idlhy0218/ZOA-zotero-obsidian-ai.git
   cd ZOA-zotero-obsidian-ai
   ```

2. **의존 라이브러리 설치**:
   ```bash
   pip install -r requirements.txt
   ```

3. **프로그램 구동**:
   - **Windows**: **`ZOA.bat`**를 더블클릭 (또는 터미널에서 `python zoa.py` 실행).
   - **macOS**: **`ZOA.command`**를 더블클릭 (또는 터미널에서 `./ZOA.command` / `python3 zoa.py` 실행).

> **보안 안내**: 모든 API Key는 외부로 절대 전송되지 않으며, 앱/스크립트가 위치한 폴더 내 로컬 `.env` 파일(macOS는 `~/.zoa/.env`)에만 안전하게 저장됩니다.

---

## 주요 기능

| 기능                   | 설명                                                                                                                      |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| **다중 AI 지원**       | Google Gemini, Anthropic Claude, OpenAI, DeepSeek — Settings에서 제공사와 모델을 자유롭게 전환                            |
| **컬렉션 선택기**      | Zotero 컬렉션을 실시간 검색하고 다중 선택                                                                                 |
| **PDF 전체 본문 요약** | 저자/연도/제목 기반 자동 PDF 매칭, 최대 N페이지 추출(설정 가능)                                                           |
| **초록 폴백**          | PDF를 찾지 못할 경우 Zotero 초록 기반 요약으로 자동 전환                                                                  |
| **구조화 요약 출력**   | 모든 요약을 4개 섹션으로 정리: 연구 목적, 방법론, 핵심 결과, 키워드                                                       |
| **AI 프롬프트 커스텀** | Settings 패널에서 프롬프트 템플릿 직접 수정; `{title}`, `{content_source}`, `{keyword_count}`, `{text}` 플레이스홀더 지원 |
| **Obsidian 위키링크**  | 저자, 학술지, 태그를 자동으로 `[[위키링크]]` 형식으로 변환                                                                |
| **파일명 포맷 선택**   | 4가지 방식 중 선택 (Classic, Title, Year-Author-Title, Author-Year-Title)                                                 |
| **중복 문서 처리**     | 기존 요약 노트에 대해 덮어쓰기, 건너뛰기, 병합 중 선택                                                                    |
| **최근 논문 필터**     | 최근 N일 이내 추가/수정된 논문만 처리                                                                                     |
| **Zotero 노트 동기화** | Zotero 공식 Web API를 통해 각 논문 아이템 아래에 생성된 AI 요약을 하위 노트(Child Note)로 자동 추가                       |
| **⚙ Settings 패널**    | 우측 상단 톱니바퀴 아이콘 — 파일 직접 수정 없이 모든 설정을 GUI에서 관리                                                  |

---

## 저장되는 마크다운 구조

```markdown
---
title: "논문 제목"
authors:
  - Last, First
date: 2026
journal: "학술지명"
zotero_link: zotero://select/items/0_XXXXXXXX
---

# 논문 제목

## Bibliographic Info

- **Authors**: Last, First
- **Journal**: 학술지명
- **Date**: 2026
- **Zotero Link**: [Open in Zotero](zotero://select/items/0_XXXXXXXX)
- **PDF Status**: PDF Found
- **Zotero Tags**: 태그1, 태그2

## AI Summary (Full PDF Content)

### 1. Research Objective

### 2. Methodology

### 3. Key Results

### 4. Keywords

#Keyword1 #Keyword2 #Keyword3

---

## Original Abstract

> (Zotero에 등록된 원본 초록)
```

---

## 자주 묻는 질문

**Q. Zotmoov 플러그인이 없어도 되나요?**  
네. Zotero 기본 `storage` 폴더를 PDF 경로로 지정하면 됩니다. ZOA가 하위 폴더까지 재귀 탐색하여 PDF를 자동 매칭합니다.

**Q. Zotero 데이터베이스 경로를 모르면 어떻게 하나요?**  
설정 마법사의 해당 항목을 빈칸으로 두고 진행하세요. Zotero가 기본 경로에 설치되어 있으면 자동으로 감지됩니다.

**Q. API 호출 요금이 발생하나요?**  
네, 하지만 비용이 극도로 저렴합니다. 일반적인 **30페이지 분량의 학술 논문 (~25,000 토큰)** 기준, 각 제공사별 엔트리(최저가) 모델의 1회 요약 예상 비용은 다음과 같습니다.
*   **Google Gemini** (`gemini-3.5-flash-lite` / `gemini-4-hydrogen`): **무료** (Google AI Studio Free Tier 활용 시) 또는 **약 4~15원** ($0.003–$0.01)
*   **DeepSeek** (`deepseek-flash`): **약 5원** ($0.004)
*   **OpenAI** (`gpt-6-luna`): **약 6원** ($0.004)
*   **Anthropic Claude** (`claude-haiku-5-5`): **약 10~20원** ($0.005–$0.015)
*(2026년 하반기 기준. `claude-opus-5-5`, `gpt-6.2-astra`, `gemini-4-carbon` 같은 고성능 플래그십 모델은 모델 등급에 따라 비용이 더 높습니다.)*

**Q. 입력한 API Key가 외부로 유출될 위험이 있나요?**  
아니요. 모든 API Key는 외부 서버로 절대 전송되지 않으며, 사용자 PC 내부의 로컬 `.env` 파일(macOS의 경우 `~/.zoa/.env`)에만 안전하게 저장됩니다. 안심하고 사용하셔도 됩니다.

---

## 버그 제보

**[→ GitHub Issues에서 제보하기](https://github.com/idlhy0218/ZOA-zotero-obsidian-ai/issues)**  
스크린샷과 앱 하단 **Execution Log**의 내용을 함께 첨부해 주시면 빠른 해결이 가능합니다.

---

## 주요 업데이트 내역 (Major Updates)

- **v1.0.4 (2026-11 업데이트): 최신 2026-11 API 모델 라인업, 순수 파이썬 Gemini REST 클라이언트 및 안정성 개선**:
  - **최신 2026-11 AI 모델 라인업 반영**: Google Gemini(`gemini-4-carbon`, `gemini-4-neon`, `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`), Anthropic Claude(`claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` 등), OpenAI(`gpt-6.2-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna` 등), DeepSeek(`deepseek-v4-pro`, `deepseek-flash`) 최신화 및 구형/deprecated 모델 자동 매핑 추가.
  - **순수 파이썬 Gemini Interactions API v1 REST 클라이언트**: deprecated된 `google-generativeai` SDK를 제거하고 표준 라이브러리(`urllib.request`) 기반의 Gemini Interactions API v1 클라이언트로 전환하여 모든 AI 제공사 무의존성 REST 통합 완료.
  - **버그 및 불일치 전면 수정**: `merge` 중복 처리 모드 구현, `CUSTOM_PROMPT` 토글 정확 반영, Zotero SQLite 날짜 파싱(`USE_RECENT`) 및 URI 경로 이스케이프 개선, Zotero 첨부 PDF 직접 조회 후 파일명 매칭 폴백, `#Keyword` 해시태그 위키링크 손상 방지, 백그라운드 스레드 UI 호출 안전화 및 AI 실패 시 노트 덮어쓰기 방지.

- **v1.0.4: UI/UX 대폭 개선, 실시간 진행 정보 카드 및 Zotero 동기화 가이드 강화 (2026-09-23)**:
  - **헤더 구성 요약 뱃지 바**: 현재 선택된 AI 제공자, 모델명, Zotero 노트 동기화 활성화 여부를 상단 헤더에서 한눈에 직관적으로 확인할 수 있는 뱃지 UI 추가.
  - **컬렉션 자동 로딩 및 빈 상태 안내(Empty State)**: 앱 실행 시 유효한 Zotero 경로가 설정되어 있으면 컬렉션을 자동으로 로드하며, 미선택 시 직관적인 안내 카드를 표시.
  - **실시간 처리 현황 카드 (Section 03)**: 논문 처리 중 현재 분석 중인 논문 제목, 세부 처리 단계(추출, 프롬프트 전송, 마크다운 저장, Zotero 싱크), 완료/스킵/잔여 수량 통계를 실시간으로 안내.
  - **Zotero Cloud 동기화 알림 강화**: Zotero Web API로 작성된 하위 노트가 데스크톱 앱에 즉각 반영되지 않을 경우 동기화 단축키(`Ctrl+Shift+S`) 안내 및 클라이언트 재실행 팁을 실행 로그와 툴팁에 명시.

- **Zotero Web API 하위 노트 동기화, 최신 AI 모델 및 ASD-STE100 프롬프트 개편 (2026-09-22)**:
  - **Zotero 하위 노트 자동 추가**: Obsidian 마크다운 저장과 동시에 Zotero 공식 Web API를 통해 해당 논문 아이템의 하위 노트(Child Note)로 AI 요약을 자동 등록 (`Settings`에서 온/오프 가능, 외부 의존성 없는 초경량 표준 라이브러리 구현).
  - **2026-09 최신 AI 모델 라인업 지원**:
    - **Google Gemini**: 최신 플래그십 `gemini-3.8-flash`, `gemini-3.7-flash` 추가.
    - **Anthropic Claude**: 최신 5세대 플래그십 `claude-opus-5-5`, `claude-fable-5-1` 추가.
    - **OpenAI**: 차세대 주력 플래그십 `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna` 추가.
    - **DeepSeek**: 공식 표준 초고속 모델 `deepseek-flash` 추가.
  - **ASD-STE100 간결 기술 영어(Simplified Technical English) 원칙 기반 프롬프트 개편**:
    - 문장당 20~25단어 엄격 제한, 능동태 및 단순 시제 우선, 학술 미사여구(filler) 및 불필요한 명사 나열 배제.
    - 연구 목적, 방법론(처치 및 결과 변수, 식별 전략), 핵심 결과(효과 방향 및 통계적 유의성) 추출 지침 표준화로 가독성과 학술 요약 정확도 대폭 개선.

- **최신 AI 모델 API 지원 추가 (2026-07-23)**: 주요 AI 제공사의 신규 모델 API 지원 업데이트:
  - **Google Gemini**: `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-pro-preview`, `gemini-3.1-flash-live-preview` 등 추가
  - **Anthropic Claude**: `claude-fable-5`, `claude-sonnet-5`, `claude-sonnet-4-6`, `claude-haiku-4-5-20251001` 추가
  - **OpenAI**: `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.5`, `gpt-5.4`, `gpt-5.4-mini`, `gpt-4.5`, `o3`, `o3-pro`, `o4-mini` 추가
  - **DeepSeek**: `deepseek-v4-pro`, `deepseek-v4-flash` 추가
  - **스마트 기본 모델 선택**: 제공사 변경 시 성능과 비용 밸런스를 고려한 중간급 모델(Mid-tier power model)이 기본으로 선택되도록 자동 설정.

---

## 라이선스

[CC BY-NC 4.0 라이선스](LICENSE) — Copyright (c) 2026 Heeyoung Lee.
