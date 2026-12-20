## Overview

| Stage | Data | Start | KV tokens | Chat | 1-stream tok/s | Batch 1/4/8 tok/s | Chart | Shapes | COCO recall | Killboy exact (4/req, sequential) |
|---|---|---|---|---|---|---|---|---|---|---|
| glimmer-bf16-tp2-drafter | v1-padded | 232 s | 205,315 | 13/13 | 84.4 | 96/193/315 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-bf16-tp2-tput | v1-padded | 332 s | 345,450 | 13/13 | 21.8 | 22/71/114 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-fp8-1gpu | v1-padded | 322 s | 234,960 | 13/13 | 22.6 | 23/70/140 | pass | pass | 0.854 | 36/40 (90%) |
| llama-glimmer-np4 | clipped-v2 | 20 s | n/a | 13/13 | 104.5 | 170/132/164 | pass | pass | 0.854 | 34/40 (85%) |

## Image labeling throughput: crops per second (exact-class accuracy)

Config `NcropsxM` = N crops per request, M requests in flight; `4crops_x1` is the pipeline's current pattern.

| Stage | 4crops_x1 | 4crops_x4 | 4crops_x8 | 4crops_x16 | 1crops_x16 | 8crops_x8 | 16crops_x4 | lean_8crops_x8 | lean_16crops_x4 | lean_16crops_x8 |
|---|---|---|---|---|---|---|---|---|---|---|
| glimmer-bf16-tp2-drafter | 1.38 /s (90%) | 3.62 /s (92%) | 5.0 /s (90%) | 4.89 /s (88%) | 2.14 /s (80%) | 4.9 /s (90%) | 5.65 /s (88%) | n/a | n/a | n/a |
| glimmer-bf16-tp2-tput | 0.42 /s (90%) | 1.58 /s (88%) | 2.22 /s (90%) | 3.15 /s (90%) | 2.18 /s (82%) | 2.08 /s (88%) | 1.44 /s (80%) | 2.48 /s (90%) | 2.56 /s (92%) | 2.91 /s (90%) |
| glimmer-fp8-1gpu | 0.49 /s (88%) | 1.63 /s (90%) | 2.38 /s (90%) | 3.27 /s (92%) | 2.29 /s (82%) | 2.6 /s (88%) | 1.56 /s (85%) | 2.42 /s (88%) | 2.99 /s (88%) | 2.53 /s (90%) |
| llama-glimmer-np4 | 1.7 /s (90%) | 1.92 /s (90%) | 1.99 /s (88%) | 1.73 /s (88%) | 0.87 /s (82%) | 2.82 /s (90%) | 3.03 /s (88%) | 2.95 /s (88%) | 3.54 /s (88%) | 3.45 /s (90%) |

## Crop size and contact sheets: accuracy, tokens per crop, crops/s (8 crops or tiles per request, 8 in flight)

| Stage | crops_112 | crops_224 | crops_336 | crops_448 | sheet_2x2_t224 | sheet_3x3_t224 | sheet_3x3_t336 | sheet_4x4_t224 | paired_export_224 | orig_224 | orig_336 | orig_448 | orig_672 | orig_896 | orig_sheet_3x3_t336 | orig_sheet_3x3_t448 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| glimmer-fp8-1gpu | 78%, 76 tok/crop, 2.48/s | 88%, 115 tok/crop, 3.36/s | 88%, 181 tok/crop, 2.53/s | 92%, 272 tok/crop, 2.11/s | 82%, 197 tok/crop, 2.52/s | 75%, 134 tok/crop, 2.04/s | 75%, 218 tok/crop, 2.77/s | 78%, 104 tok/crop, 2.11/s | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np4 | 80%, 77 tok/crop, 2.88/s | 90%, 117 tok/crop, 2.7/s | 92%, 185 tok/crop, 2.46/s | 90%, 280 tok/crop, 1.72/s | 88%, 197 tok/crop, 2.19/s | 78%, 134 tok/crop, 2.33/s | 85%, 218 tok/crop, 2.19/s | 80%, 104 tok/crop, 4.06/s | 88%, 117 tok/crop, 3.0/s | 88%, 117 tok/crop, 2.11/s | 88%, 185 tok/crop, 2.26/s | 92%, 280 tok/crop, 1.92/s | 90%, 552 tok/crop, 1.11/s | 88%, 933 tok/crop, 0.69/s | 80%, 218 tok/crop, 2.5/s | 92%, 335 tok/crop, 1.74/s |

## One answer per cluster (one request per true class, up to 8 crops each)

| Stage | Mode | Clusters | Correct | Crops covered per s | Prompt tok/cluster | Completion tok/cluster |
|---|---|---|---|---|---|---|
| glimmer-fp8-1gpu | crops | 7 | 5 (71%) | 3.36 | 840 | 108 |
| glimmer-fp8-1gpu | sheet | 7 | 5 (71%) | 6.9 | 983 | 74 |
| llama-glimmer-np4 | crops | 7 | 5 (71%) | 3.96 | 851 | 93 |
| llama-glimmer-np4 | sheet | 7 | 5 (71%) | 4.98 | 983 | 72 |

## Original 17-26 MP photos: send as is or resize first (one at a time)

| Stage | Size sent | Photos | Errors | Mean s | Mean prompt tokens | Mean MB | Agrees with original |
|---|---|---|---|---|---|---|---|
| glimmer-fp8-1gpu | original | 6 | 0 | 8.39 | 4541 | 7.49 | 6/6 |
| glimmer-fp8-1gpu | long_side_2048 | 6 | 0 | 6.19 | 4095 | 0.47 | 6/6 |
| glimmer-fp8-1gpu | long_side_1568 | 6 | 0 | 6.44 | 2557 | 0.31 | 6/6 |
| glimmer-fp8-1gpu | long_side_1024 | 6 | 0 | 4.42 | 1349 | 0.15 | 5/6 |
| glimmer-fp8-1gpu | long_side_768 | 6 | 0 | 5.02 | 971 | 0.09 | 6/6 |
| llama-glimmer-np4 | original | 6 | 0 | 11.61 | 4541 | 7.49 | 6/6 |
| llama-glimmer-np4 | long_side_2048 | 6 | 0 | 9.16 | 4095 | 0.47 | 6/6 |
| llama-glimmer-np4 | long_side_1568 | 6 | 0 | 4.93 | 2557 | 0.31 | 6/6 |
| llama-glimmer-np4 | long_side_1024 | 6 | 0 | 2.39 | 1349 | 0.15 | 5/6 |
| llama-glimmer-np4 | long_side_768 | 6 | 0 | 2.0 | 971 | 0.09 | 4/6 |

## Unscored answers and failed items

### glimmer-bf16-tp2-drafter

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as a high-performance homologation special built to meet NASCAR requirements. It featured a large 429 cubic-inch V8 engine designed for racing, with a distinctive hood and unique front fenders to accommodate its size. Ford produced only a limited number for the street to satisfy rules, making it a rare and collectible car today. I am unsure of the exact production numbers, horsepower ratings, and specific performance statistics for this model. I am also unsure about the precise details of its racing history and how many units remain in existence.

**open_kv** (unscored):

> - Sliding-window layers only cache keys and values for the most recent $W$ tokens, so their cache stays fixed at $O(W)$ instead of growing with total context length $n$.
- Only a small subset of layers use global attention and retain the full $O(n)$ cache, while the majority of layers use the bounded window.
- The total KV cache therefore scales as $O(L_{\text{global}} \cdot n + L_{\text{window}} \cdot W)$ rather than $O(L \cdot n)$ for all layers, dramatically reducing memory for long contexts.

### glimmer-bf16-tp2-tput

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's NASCAR-homologation muscle car, built to legitimize a massive big-block engine in a production Mustang. It was powered by a 429-cubic-inch V8, commonly called the Boss 429, that was larger and more specialized than the engines in most other Mustangs of the era. Its most distinctive feature was a reshaped front end with a fiberglass hood and fenders to clear the tall engine, giving it a unique look compared with regular 1969 Mustangs. It is remembered as a high-performance, limited-production car with strong collector value today, rather than as a practical daily driver. I am unsure of the exact original production numbers, precise horsepower ratings, and exact pricing for different trim or option combinations, so I am not stating specific figures for those.

**open_kv** (unscored):

> - Sliding-window layers only attend to the most recent $W$ tokens, so their keys and values for older tokens can be evicted once they leave the window, capping their cache at $O(W)$ per layer instead of $O(L)$ for sequence length $L$.
- Global attention layers must retain keys and values for the entire context to preserve long-range dependencies, but using them only in a minority of layers means only those few layers incur the full $O(L)$ cost.
- Mixing the two makes total KV cache size proportional to the number of global layers times $L$ plus the number of sliding-window layers times $W$, which is much smaller than $O(\text{all layers} \times L)$ when $W \ll L$ and most layers use local attention.

### glimmer-fp8-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's homologation effort to make a street-legal version of its 429 cubic-inch Boss big-block V8 for NASCAR competition. It featured a large 429 cubic-inch V8 adapted from the Ford Super Duty engine program, a four-speed manual, and distinctive flared front fenders to clear the wide engine. Performance figures often cited are around 375 horsepower, though Ford did not officially publish a rating for the engine in the Mustang. Only about 1,000 were built for 1969, making it a rare and collectible muscle car. I'm unsure of the exact production number and the precise horsepower rating, as published figures vary by source.

**open_kv** (unscored):

> - Sliding-window layers only store keys and values for the most recent fixed window of tokens, so their per-layer KV cache grows as O(window size) rather than O(context length).
- Global attention layers retain keys and values for the entire sequence, but using them sparsely means only a few layers incur this full-length O(context length) cost.
- The mixed stack therefore uses a much smaller average cache per layer than an all-global model, enabling long contexts with substantially less memory.

### llama-glimmer-np4

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's homologation special built to meet NASCAR rules for a 429 cubic-inch big-block engine. It featured a high-performance 429 engine producing roughly 375 horsepower as rated by Ford, though actual output was likely higher. Its distinctive features included a fiberglass hood with twin scoops, a front grille opening, and a unique rear spoiler and stripes. The car was built in limited numbers, with only a few thousand produced, making it a sought-after collector car. I am unsure of the exact production total and the precise factory horsepower rating because sources vary on both figures.

**open_kv** (unscored):

> - Sliding-window layers store key-value vectors only for a fixed recent window of size `W`, rather than for the entire sequence length `L`, so their KV cache stays bounded as context grows.
- In a mixed architecture, only a subset of layers use global attention and require `L` cached entries, while the majority use sliding windows and require only `W`, making total cache approximately `n_global × L + n_sliding × W` instead of `n_total × L`.
- Global layers preserve long-range dependencies, so the model can still attend across the full context without paying full-context KV memory costs in every layer.

