# 곁 — 소아청소년과 개원 입지 데이터 서비스

> 소아청소년과 의원을 연다면, 아이 수에 비해 소아과가 부족한 시군구는 어디인가?

시군구별 소아(0~14세) 인구 1만 명당 소아청소년과 의원 수를 계산해, 개원 후보 지역을 좁혀 주는 서비스입니다.

## 화면

| 메인 (개원 후보지 순위) | 상세 (시군구 하나) |
|---|---|
| ![메인 화면](docs/screens/main.png) | ![상세 화면](docs/screens/detail.png) |

- 화면 위쪽에 **데이터 기준일**(인구 기준월, 심평원 수집일)이 `/meta` 값 그대로 표시됩니다.
- 순위표의 `상세 보기 →` 를 누르면 그 시군구의 의원 목록·위치·연도별 개원 수가 나옵니다.
- 지도는 인터넷에 연결돼 있어야 배경 지도가 보입니다. 연결이 막혀 있으면 점만 보입니다.

## 설치와 실행

Python 3.13 새 가상환경에서 아래 순서대로 설치·실행해 확인했습니다 (테스트 26개 통과, 12/04).

```bash
git clone https://github.com/Ahyeon1223/geot-pediatric-site.git
cd geot-pediatric-site
python -m venv .venv
# Windows: .venv\Scripts\activate   /   macOS·Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 1) 인증키가 없을 때 (교차 실행 기본)

`data/sample/` 의 서울 샘플(25개 구, 의원 443곳)로 바로 실행됩니다. `.env` 는 만들지 않아도 됩니다.

```bash
uvicorn src.api:app --reload      # 창 1: 서버 → http://127.0.0.1:8000/docs
streamlit run app.py              # 창 2: 화면 → http://localhost:8501
```

- 서버 없이 `streamlit run app.py` 만 실행해도 됩니다. 이때 화면은 `src/api.py` 의 계산 함수를 직접 불러 씁니다.
- 화면 맨 아래에 "서버(API)에서 받음 / 서버 없이 데이터 파일을 직접 읽음" 중 어느 쪽인지 표시됩니다.
- 서버 주소가 다르면 `GEOT_API_URL=http://내주소:8000 streamlit run app.py` 처럼 지정합니다.
- 확인할 값: 서울 1위 서대문구 4.01, 종로구 상세(`?code=11110`) 4.51, `/summary` 시군구 25·의원 443.

### 2) 인증키가 있을 때 (전국 데이터 다시 만들기)

1. 공공데이터포털에서 "건강보험심사평가원_병원정보서비스" 활용신청 → 인증키 발급
2. `.env.example` 을 복사해 `.env` 로 바꾸고 `HIRA_API_KEY=` 뒤에 키 입력 (`.env` 는 `.gitignore` 에 있어 올라가지 않음)
3. 심평원 수집: `python src/collect.py` → `data/raw/hira_pediatric_candidates.csv` (16개 시도, 14,191건)
4. KOSIS 인구는 키 없이 내려받습니다: KOSIS에서 "행정구역(시군구)별/1세별 주민등록인구"(DT_1B04006) 2026년 월자료 `101_DT_1B04006_M_2026.csv` 를 `data/raw/` 에 넣기
5. 정리·결합: `python src/clean.py` → `data/processed/regions.csv`(256개 시군구), `clinics.csv`(2,116곳), `reports/` 매핑표
6. 위 1)과 같은 명령으로 서버·화면 실행. `data/processed/regions.csv` 가 있으면 샘플 대신 그 파일을 씁니다.
7. 건수 검증표 다시 만들기: `python src/count_check.py` / 샘플 다시 만들기: `python src/make_sample.py` (기본: 서울)

인증키가 없으면 `collect.py` 는 "`.env 파일에 HIRA_API_KEY가 없습니다.`" 를 띄우고 멈춥니다.

### 테스트

```bash
python -m pytest tests
```

`tests/test_sample.py` 는 샘플 데이터 화면 값이 건수 검증표와 같은지 확인합니다
(1위 서대문구 10 ÷ 24,934 × 10,000 = 4.01, 종로구 4 ÷ 8,870 × 10,000 = 4.51).

## 제출 문서

| 문서 | 위치 |
|---|---|
| 요구사항 1쪽 | [docs/요구사항.md](docs/요구사항.md) |
| 건수 검증표 | [reports/count_check.md](reports/count_check.md) (코드가 만든 표), [docs/건수검증표_1127.pdf](docs/건수검증표_1127.pdf) (11/27 제출본) |
| 프롬프트 기록 | [docs/prompts.md](docs/prompts.md) |
| 한계 대응방안 | [docs/한계_대응방안.md](docs/한계_대응방안.md) |
| 데이터 파트 안내 | [reports/data_part.md](reports/data_part.md) |

## 사용한 데이터

| 구분 | 데이터 | 받는 방법 |
|---|---|---|
| 수집 (API) | 건강보험심사평가원 병원정보서비스 | 공공데이터포털 Open API |
| 결합 | 행정안전부 주민등록 연령별 인구 (시군구) | KOSIS |
| 매핑 | 행정표준코드 (시군구) | 행정표준코드관리시스템 |

## 폴더 구조

```
├── app.py                  Streamlit 화면 (메인 순위 + 시군구 상세)
├── src/
│   ├── collect.py          심평원 API 수집 (인증키 필요)
│   ├── clean.py            정리·결합 → data/processed
│   ├── indicators.py       보조 지표 계산 (인접 합산, 의사 수)
│   ├── api.py              FastAPI 서버
│   ├── count_check.py      건수 검증표 생성
│   ├── make_sample.py      시도 샘플 생성
│   ├── build_adjacency.py  인접 시군구 표 생성
│   └── test_hira_api.py    심평원 API 시험 호출
├── data/
│   ├── raw/                원본 (GitHub에 올리지 않음)
│   ├── reference/          인접 시군구 표
│   └── sample/             인증키 없이 실행할 때 쓰는 서울 샘플
├── docs/                   요구사항, 프롬프트 기록, 한계 대응방안, 화면 캡처, 검증표 PDF
├── reports/                건수 검증표, 데이터 파트 안내, API 시험 결과
└── tests/                  테스트 (서버, 보조 지표, 샘플 값)
```

## 역할

| 역할 | 담당 | 맡은 일 |
|---|---|---|
| 데이터 | 김재헌 | collect.py, clean.py, 매핑표, 건수 검증표 |
| 서버 | 고우영 | FastAPI 엔드포인트, 예외 처리, 테스트 |
| 화면 | 김아현 | Streamlit 화면, README, 샘플 데이터 실행 |

## 경영적 시사점과 한계

전국 데이터(256개 시군구, 의원 2,116곳, 0~14세 5,101,441명) 기준입니다.

- **전국 평균은 소아 1만 명당 4.15곳**이고, 서울 평균은 5.61곳입니다. 서울 안에서도 서대문구(4.01)·강북구(4.12)·성북구(4.42)는 서울 평균보다 낮아, 같은 시도 안에서도 후보지가 갈립니다.
- **의원이 한 곳도 없는 시군구가 58곳**이고 모두 군 지역입니다. 지표상 가장 부족하지만 소아 인구 자체가 적어(1,000명 미만 4곳은 기본 순위에서 제외), 개원보다는 공공·순회 진료의 영역일 수 있습니다.
- **새로 여는 소아청소년과 의원은 줄고 있습니다** (지금 영업 중인 곳의 개설 연도: 2019년 86곳 → 2025년 44곳). 경쟁이 늘어나는 지역인지 상세 화면의 연도별 개원 수로 함께 봐야 합니다.
- 활용: 순위표로 후보를 3~5곳으로 좁힌 뒤, 상세 화면의 의원 위치·인접 지역 합산 지표로 답사 지역을 정합니다.

한계: 기관명에 '소아'가 있는 의원만 셉니다(서울 확인 결과 실제 누락 3곳). 시군구 경계를 넘는 진료 수요, 임대료·유동인구, 병원급 소아과, 야간 진료는 반영하지 않습니다. 수집 시점(2026-11-22) 스냅샷이라 폐업 시점은 알 수 없습니다. 보조 지표와 대응 내용은 `docs/한계_대응방안.md` 에 있습니다.
