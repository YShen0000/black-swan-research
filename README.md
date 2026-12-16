<div align="center">

# 🦢 Black Swan Research

**A "vaccine" for market crashes: forecast how each stock reacts to the next Black Swan event, then build the portfolio that survives it.**

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![Jupyter](https://img.shields.io/badge/Jupyter-notebooks-F37626?logo=jupyter&logoColor=white)
![PyPortfolioOpt](https://img.shields.io/badge/MVO-PyPortfolioOpt-4B8BBE)
![scikit-learn](https://img.shields.io/badge/clustering-K--Means%20%C2%B7%20DTW-F7931E?logo=scikitlearn&logoColor=white)
![Universe](https://img.shields.io/badge/universe-S%26P%20100%20%C2%B7%20S%26P%20500-0A3161)

[Introduction (PDF)](Black-Swan%20Research%20Introduction.pdf) · [Training](training/) · [Projects](Projects/) · [Data](data/)

</div>

**2026-12 · A 股研究入口**：[历史复盘与转型](docs/PROJECT_REVIEW_2026-12.md) · [A 股回测、工作台与使用说明](research/README.md) · [实验约定](research/PROTOCOL.md)。以下为原始美股研究背景，并非 A 股实盘说明。

**交互研究实验室**：本机运行 `python3 -m research.studio`。查看[分支架构与准入标准](research/FRAMEWORK.md)、[研究导图及操作流程](research/README.md#研究实验室)和[学习增量复盘](research/CN22.md)。只读冻结行情，模拟交易，不连接券商。

---

## 🧭 The idea

The research catalogs **15 recorded Black Swan windows** (the historical set plus the later `Swan11` window). For every stock it measures a **Swan Beta**: how hard the stock fell relative to the market in each of those events. Swan Beta is now treated as a candidate risk feature, not a standalone forecasting or optimization guarantee.

The model has three jobs:

1. **Anticipate** potential downturns.
2. **Position** the portfolio to minimize losses in a Black Swan market.
3. **Optimize** returns during such times.

## ⚙️ The pipeline

```mermaid
flowchart LR
    A["📉 Swan Betas<br/>per stock, per event<br/>(e.g. Swan4 → Swan8)"] --> B["🔮 Forecast next beta<br/>Holt estimation"]
    B --> C["🧩 Preselection<br/>K-Means / DTW +<br/>hierarchical clustering"]
    C --> D["💥 Shock injection<br/>price × (1 − β · market drop)"]
    D --> E["⚖️ Mean-Variance Optimization<br/>returns, GARCH volatility,<br/>max drawdown"]
    E --> F["📊 Type E report<br/>weights · trades ·<br/>injected results"]
```

| Step | What happens |
|---|---|
| **Swan Beta** | Sensitivity of each stock to past Black Swan drops. `data/SwanBeta/` holds S&P 100 and S&P 500 tables |
| **Forecast** | Holt's method extrapolates each stock's next Swan Beta from its history (`Projects/Holt Estimation`) |
| **Preselect** | Cluster stocks by Swan Beta (K-Means, or DTW distance with hierarchical clustering) and keep the safest representatives. **MVO DB** is the refined preselection |
| **Inject** | Apply the predicted market drop to each stock in proportion to its beta, to simulate the crash in the price data |
| **Optimize** | Mean-variance optimization with PyPortfolioOpt, using multi-horizon returns, GARCH volatility and maximum drawdown; compare Sharpe ratios against the previous weights |
| **Report** | Export `weights.csv`, `injected_results.csv` and `tradeinfo.csv`, and present them as a Type E graph in Excel |

## 🗂️ Repository map

| Path | Contents |
|---|---|
| 🎓 [`training/`](training/) | The onboarding path: **① MVO** → **② MVO DB** → **③ Gap Testing** (monthly rebalance). Each part has its own README, documentation and runnable notebook |
| 🧪 [`Projects/MVO DB`](Projects/MVO%20DB) | MVO DB research for Swan8–Swan11 on S&P 100 and S&P 500, with equal and unequal betas |
| 🧪 [`Projects/MVO DB+Holt`](Projects/MVO%20DB+Holt) | MVO DB with Holt-forecast betas; cluster evaluation for Swan11 |
| 🧪 [`Projects/Holt Estimation`](Projects/Holt%20Estimation) | Simple Holt estimate model and sample forecasts |
| 🧪 [`Projects/Gradient Matrix Test`](Projects/Gradient%20Matrix%20Test) | Gradient-matrix tests: how the results move with the number of clusters (K = 5–8) for Swan9 on the S&P 100 (OEX), and for Swan10d |
| 🤖 [`Projects/Automated Testing Scripts`](Projects/Automated%20Testing%20Scripts) | Automated S&P 100 / S&P 500 runs and gradient tests using actual betas |
| 〰️ [`dtw_result/`](dtw_result) | DTW-clustered MVO for Swan4–8, with injected results and the preselected stocks |
| 🔧 [`v2/`](v2) | Fixed, function-based MVO2 baseline plus a side-by-side comparison with the original notebook. The bugs and data notes are listed in its README |
| 💾 [`data/`](data) | Swan Betas, Holt estimates, MVO components (market drops, adjusted prices, weights) and `optdata` |

## 🚀 Getting started

1. Read the [introduction](Black-Swan%20Research%20Introduction.pdf), then follow [`training/MVO`](training/MVO) → [`training/MVO DB`](training/MVO%20DB) → [`training/Gap Testing`](training/Gap%20Testing).
2. For training runs, use `All_SwanBeta100_MVO2` and `optdata_MVO2` from [`data/`](data).
3. The notebooks are written for Google Colab. Uploading the whole `data/` folder at once saves picking files for every run.

> 📝 MVO DB on the S&P 500 is still open research, and Swan9 cannot run on the S&P 500 yet because the matching `optdata` is missing.

## 📬 Contact

For questions about the repository, or merge requests to the main branch:

- Dennis Hu: huchenghongyochino@gmail.com
- Shuda Yang: yangshuda215@gmail.com

<div align="center"><sub>Shepherd Venture · Black Swan Research</sub></div>
