# 18 — Blocked (incomplete sources) and excluded

**A coding agent must not implement anything in this file.** Filling the gaps by
invention would produce a strategy no source supports.

## 1. Incomplete (11)

To unblock: read the named source, write a rules sheet (entry, exit, parameters,
instrument, evidence, adaptations), get owner approval, then add a spec to 11–17.

| ID | Strategy | Known | Missing |
|---|---|---|---|
| TR-26 | Pivot-point sequence (Pruitt 1) | pivot high → 2% pullback → higher pivot high → pullback → breakout | pivot definition, trigger level, exits |
| TR-28 | Adaptive channel breakout (Ruggiero 7) | channel length = dominant cycle; MEM window 30, 6 poles; stop entry | estimator definition, selection of dominant cycle, reference values |
| TR-29 | MEM prediction trading (Ruggiero 7) | long when `pred > pred[2]` and `pred[4] > pred[2]`; exit after ¼ cycle; weekly D-Mark 24/12/4 | same estimator; cycle-mode detector (OV-10) |
| MR-07 | Normalized Envelope Indicator (Kestner 8) | `NEI=(C-SMA50)/σ50`; ranks 10 and 40 of last 50; fade re-entry | band formula adds a unitless value to a price; exits |
| MR-19 | Key reversal day (Ruggiero 4) | new low, close above prior close → buy stop at prior high | "market set up" condition; exits |
| IM-04 | Intermarket + MEM (Ruggiero 7) | both predictions positive, price-minus-MA oscillators negative; 20/30, 30, 6, 6 | estimator, data, exits |
| IM-06 | Neural-network timing (Ruggiero 17–19) | intermarket features | chapters not extracted: architecture, targets, training windows |
| IM-07 | Candlestick recognition (Ruggiero 12–14) | one dark-cloud example with RSI and correlation filter | pattern definitions, exits |
| IM-08 | COT / fundamentals (Ruggiero 3, 5; Pruitt 3) | trade only with commercials' net side | chapters not extracted; COT feed |
| SE-03 | K-data time line (Ruggiero 2) | cumulative average change by weekday/month | turning-point rule, holding rule |
| EV-02 | Post-earnings drift (Chan 2, 7) | hold in direction of surprise | surprise measure, threshold, horizon; data (D-06) |

Related blocked components: OV-10 (cycle mode, needs MEM), EX-08 `divergence` exit,
IM-05 gene templates (14 §7).

**MEM estimator unblock criteria:** a written algorithm (Burg), and tests recovering a
synthetic sinusoid's period within 5% for periods 10–50 bars with SNR 10 dB, causal.

## 2. Excluded (2)

| ID | Strategy | Reason |
|---|---|---|
| MM-01 | Options market making / premium business | firm rule F-18: taker only |
| MM-02 | Avellaneda–Stoikov and related quoting (and other high-frequency microstructure methods) | F-18 |

Reconsidering requires a change to the firm rules, not to this repo.

## 3. Acceptance
AT-18.1: no registry id carries a catalogue ID listed here.
