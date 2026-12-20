# CryptoSignalEngine

A hourly pipeline for spot crypto markets on **Nobitex**. It downloads closed candles, computes 59 technical indicators per candle, runs a set of independent trading strategies over those indicators, stores every signal they emit, and pushes the strongest ones to **Telegram** and/or **email** according to a rule file. It can also watch positions you have actually bought (take-profit, stop-loss, trailing stop, sell signals, RSI/MACD warnings) and replay stored signals against stored candles in a realistic backtester.

> **Not financial advice.** The engine produces signals and alerts. It never places orders. A stored signal is not evidence of profitability; use the backtester and look at *edge vs baseline* on out-of-sample data before trusting any strategy.

The design rule everything else follows: **strategies are pure functions of an `indicator_values` DataFrame.** They never touch the database or the network. Services read the data, call the strategy, and persist the result. That is what makes strategies testable, backtestable, and safe to run incrementally.

---