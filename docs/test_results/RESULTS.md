## Overview

| Stage | Data | Start | KV tokens | Chat | 1-stream tok/s | Batch 1/4/8 tok/s | Chart | Shapes | COCO recall | Killboy exact (4/req, sequential) |
|---|---|---|---|---|---|---|---|---|---|---|
| gemma4-12b-qat-1gpu | clipped-v2 | 231 s | 475,815 | 13/13 | 67.3 | 67/256/480 | pass | pass | 0.729 | 28/40 (70%) |
| gemma4-31b-qat-1gpu | clipped-v2 | 241 s | 103,190 | 13/13 | 31.5 | 32/120/224 | pass | pass | 0.854 | 33/40 (82%) |
| llama-inkling-np4 | clipped-v2 | 10 s | n/a | 13/13 | 71.9 | 79/116/166 | pass | pass | 0.854 | 29/40 (72%) |
| llama-inkling-np8 | clipped-v2 | 10 s | n/a | 13/13 | 73.2 | 80/123/156 | pass | pass | 0.854 | 27/40 (68%) |
| glimmer-bf16-tp2-drafter | v1-padded | 232 s | 205,315 | 13/13 | 84.4 | 96/193/315 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-bf16-tp2-tput | v1-padded | 332 s | 345,450 | 13/13 | 21.8 | 22/71/114 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-bf16-tp2-drafter-v2 | clipped-v2 | 211 s | 205,315 | 13/13 | 84.0 | 94/192/311 | pass | pass | 0.854 | 35/40 (88%) |
| glimmer-bf16-tp2-imaging-n156 | clipped-v2 | 201 s | 205,315 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-bf16-tp2-fast | clipped-v2 | 341 s | 94,499 | 13/13 | 82.9 | 99/238/288 | pass | pass | 0.729 | 35/40 (88%) |
| glimmer-bf16-tp2-fast-plus | clipped-v2 | 212 s | 94,499 | 13/13 | 82.3 | 98/238/284 | pass | pass | 0.729 | 35/40 (88%) |
| glimmer-bf16-tp2-fast-capacity | clipped-v2 | 231 s | 94,499 | 13/13 | 82.6 | 98/238/302 | pass | pass | 0.729 | 35/40 (88%) |
| glimmer-bf16-tp2-labels | clipped-v2 | 201 s | 205,315 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-bf16-tp2-imaging-n156-v2 | clipped-v2 | 201 s | 205,315 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-fp8-1gpu | v1-padded | 322 s | 234,960 | 13/13 | 22.6 | 23/70/140 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-fp8-1gpu-v2 | clipped-v2 | 171 s | 234,960 | 13/13 | 22.6 | 23/70/141 | pass | pass | 0.854 | 36/40 (90%) |
| glimmer-fp8-dp2 | clipped-v2 | 322 s | 234,960 | 13/13 | 22.7 | 23/78/158 | pass | pass | 0.854 | 35/40 (88%) |
| glimmer-fp8-1gpu-capacity | clipped-v2 | 161 s | 234,960 | 13/13 | 22.6 | 23/70/140 | pass | pass | 0.854 | 36/40 (90%) |
| llama-glimmer-np4 | clipped-v2 | 20 s | n/a | 13/13 | 104.5 | 170/132/164 | pass | pass | 0.854 | 34/40 (85%) |
| llama-glimmer-np8 | clipped-v2 | 11 s | n/a | 13/13 | 110.9 | 111/184/180 | pass | pass | 0.854 | 35/40 (88%) |
| llama-glimmer-labels | clipped-v2 | 20 s | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-video | clipped-v2 | 20 s | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx262k | clipped-v2 | 10 s | n/a | 13/13 | 96.4 | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx524k | clipped-v2 | 10 s | n/a | 12/13 | 108.4 | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx1m | clipped-v2 | 10 s | n/a | 13/13 | 99.2 | n/a | n/a | n/a | n/a | n/a |
| glimmer-gptq-1gpu | clipped-v2 | 272 s | 557,835 | 13/13 | 36.2 | 37/114/200 | pass | pass | 0.854 | 34/40 (85%) |
| glimmer-gptq-draft-1gpu | clipped-v2 | 321 s | 228,978 | 13/13 | 121.4 | 180/207/299 | pass | pass | 0.854 | 35/40 (88%) |
| glimmer-gptq-draft-video | clipped-v2 | 231 s | 228,069 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| qwen38-fp8-1gpu | clipped-v2 | 332 s | 167,852 | 13/13 | 22.6 | 23/84/166 | pass | pass | 0.854 | 20/40 (50%) |

## Image labeling throughput: crops per second (exact-class accuracy)

Config `NcropsxM` = N crops per request, M requests in flight; `4crops_x1` is the pipeline's current pattern.

| Stage | 4crops_x1 | 4crops_x4 | 4crops_x8 | 4crops_x16 | 1crops_x16 | 8crops_x8 | 16crops_x4 | lean_8crops_x8 | lean_16crops_x4 | lean_16crops_x8 |
|---|---|---|---|---|---|---|---|---|---|---|
| gemma4-12b-qat-1gpu | 0.2 /s (70%) | 0.43 /s (65%) | 0.67 /s (78%) | 1.25 /s (72%) | 0.89 /s (62%) | 0.69 /s (78%) | 0.66 /s (60%) | 0.85 /s (85%) | 0.77 /s (57%) | 0.78 /s (70%) |
| gemma4-31b-qat-1gpu | 0.22 /s (85%) | 0.95 /s (85%) | 1.37 /s (82%) | 1.53 /s (82%) | 0.63 /s (80%) | 0.62 /s (82%) | 0.64 /s (85%) | 1.09 /s (88%) | 0.97 /s (62%) | 1.01 /s (90%) |
| llama-inkling-np4 | 0.45 /s (60%) | 0.9 /s (70%) | 0.82 /s (68%) | 0.95 /s (78%) | 0.49 /s (68%) | 0.79 /s (68%) | 0.87 /s (68%) | 0.72 /s (62%) | 1.35 /s (75%) | 1.15 /s (62%) |
| llama-inkling-np8 | 0.45 /s (68%) | 0.37 /s (78%) | 0.67 /s (70%) | 0.84 /s (80%) | 0.59 /s (62%) | 0.84 /s (62%) | 0.3 /s (78%) | 0.55 /s (68%) | 0.35 /s (57%) | 0.47 /s (78%) |
| glimmer-bf16-tp2-drafter | 1.38 /s (90%) | 3.62 /s (92%) | 5.0 /s (90%) | 4.89 /s (88%) | 2.14 /s (80%) | 4.9 /s (90%) | 5.65 /s (88%) | n/a | n/a | n/a |
| glimmer-bf16-tp2-tput | 0.42 /s (90%) | 1.58 /s (88%) | 2.22 /s (90%) | 3.15 /s (90%) | 2.18 /s (82%) | 2.08 /s (88%) | 1.44 /s (80%) | 2.48 /s (90%) | 2.56 /s (92%) | 2.91 /s (90%) |
| glimmer-bf16-tp2-drafter-v2 | 1.36 /s (88%) | 3.77 /s (92%) | 4.93 /s (90%) | 4.57 /s (85%) | 2.13 /s (85%) | 5.32 /s (90%) | 5.78 /s (85%) | 4.38 /s (85%) | 5.45 /s (90%) | 4.87 /s (85%) |
| glimmer-bf16-tp2-imaging-n156 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-bf16-tp2-fast | 1.32 /s (88%) | 3.92 /s (92%) | 5.92 /s (90%) | 6.19 /s (88%) | 2.43 /s (85%) | 4.18 /s (92%) | 4.37 /s (85%) | 6.48 /s (92%) | 5.67 /s (92%) | 6.76 /s (90%) |
| glimmer-bf16-tp2-fast-plus | 1.37 /s (88%) | 3.84 /s (88%) | 5.64 /s (88%) | 5.39 /s (88%) | 2.32 /s (80%) | 4.3 /s (88%) | 5.58 /s (92%) | 4.58 /s (92%) | 4.81 /s (90%) | 6.25 /s (88%) |
| glimmer-bf16-tp2-fast-capacity | 1.37 /s (88%) | 4.14 /s (92%) | 3.79 /s (88%) | 6.3 /s (90%) | 2.5 /s (85%) | 4.22 /s (92%) | 4.39 /s (85%) | 7.05 /s (88%) | 5.81 /s (92%) | 9.2 /s (88%) |
| glimmer-bf16-tp2-labels | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-bf16-tp2-imaging-n156-v2 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-fp8-1gpu | 0.49 /s (88%) | 1.63 /s (90%) | 2.38 /s (90%) | 3.27 /s (92%) | 2.29 /s (82%) | 2.6 /s (88%) | 1.56 /s (85%) | 2.42 /s (88%) | 2.99 /s (88%) | 2.53 /s (90%) |
| glimmer-fp8-1gpu-v2 | 0.51 /s (88%) | 1.59 /s (88%) | 2.38 /s (88%) | 3.83 /s (88%) | 2.34 /s (82%) | 2.18 /s (88%) | 1.62 /s (85%) | 3.65 /s (88%) | 2.14 /s (88%) | 2.75 /s (85%) |
| glimmer-fp8-dp2 | 0.46 /s (85%) | 1.69 /s (88%) | 2.47 /s (88%) | 3.62 /s (88%) | 2.58 /s (82%) | 2.28 /s (90%) | 1.59 /s (85%) | 1.72 /s (90%) | 2.77 /s (88%) | 2.62 /s (85%) |
| glimmer-fp8-1gpu-capacity | 0.51 /s (88%) | 1.62 /s (85%) | 2.26 /s (82%) | 3.22 /s (88%) | 2.29 /s (80%) | 2.02 /s (88%) | 1.64 /s (88%) | 3.79 /s (88%) | 2.51 /s (88%) | 2.22 /s (88%) |
| llama-glimmer-np4 | 1.7 /s (90%) | 1.92 /s (90%) | 1.99 /s (88%) | 1.73 /s (88%) | 0.87 /s (82%) | 2.82 /s (90%) | 3.03 /s (88%) | 2.95 /s (88%) | 3.54 /s (88%) | 3.45 /s (90%) |
| llama-glimmer-np8 | 1.62 /s (85%) | 1.72 /s (85%) | 2.29 /s (85%) | 2.16 /s (85%) | 1.13 /s (82%) | 3.04 /s (90%) | 3.16 /s (88%) | 2.7 /s (90%) | 3.54 /s (85%) | 2.94 /s (88%) |
| llama-glimmer-labels | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-video | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx262k | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx524k | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| llama-glimmer-np1-ctx1m | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-gptq-1gpu | 0.73 /s (92%) | 2.43 /s (85%) | 3.73 /s (88%) | 4.98 /s (88%) | 2.87 /s (78%) | 3.83 /s (88%) | 2.11 /s (88%) | 5.2 /s (88%) | 4.36 /s (85%) | 4.02 /s (98%) |
| glimmer-gptq-draft-1gpu | 2.33 /s (90%) | 4.71 /s (92%) | 6.34 /s (88%) | 4.19 /s (88%) | 2.23 /s (82%) | 7.74 /s (95%) | 7.01 /s (90%) | 6.5 /s (92%) | 7.97 /s (90%) | 8.56 /s (88%) |
| glimmer-gptq-draft-video | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| qwen38-fp8-1gpu | 0.14 /s (48%) | 0.6 /s (50%) | 0.67 /s (60%) | 0.3 /s (48%) | 0.84 /s (60%) | 0.42 /s (50%) | 0.53 /s (52%) | 0.66 /s (52%) | 0.27 /s (42%) | 0.49 /s (52%) |

## Crop size and contact sheets: accuracy, tokens per crop, crops/s (8 crops or tiles per request, 8 in flight)

| Stage | crops_112 | crops_224 | crops_336 | crops_448 | sheet_2x2_t224 | sheet_3x3_t224 | sheet_3x3_t336 | sheet_4x4_t224 | paired_export_224 | orig_224 | orig_336 | orig_448 | orig_672 | orig_896 | orig_sheet_3x3_t336 | orig_sheet_3x3_t448 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| llama-inkling-np4 | 50%, 58 tok/crop, 1.13/s | 70%, 81 tok/crop, 0.68/s | 80%, 118 tok/crop, 0.88/s | 80%, 170 tok/crop, 0.67/s | 62%, 142 tok/crop, 0.56/s | 55%, 87 tok/crop, 0.86/s | 78%, 131 tok/crop, 0.93/s | 40%, 65 tok/crop, 0.78/s | 65%, 81 tok/crop, 0.61/s | 75%, 81 tok/crop, 0.79/s | 80%, 118 tok/crop, 1.12/s | 85%, 170 tok/crop, 0.63/s | 82%, 300 tok/crop, 0.88/s | 72%, 499 tok/crop, 0.69/s | 62%, 131 tok/crop, 0.89/s | 62%, 175 tok/crop, 0.54/s |
| llama-inkling-np8 | 48%, 58 tok/crop, 0.44/s | 70%, 81 tok/crop, 1.1/s | 78%, 118 tok/crop, 0.74/s | 85%, 170 tok/crop, 0.89/s | 62%, 142 tok/crop, 0.38/s | 55%, 87 tok/crop, 0.88/s | 70%, 131 tok/crop, 0.52/s | 42%, 65 tok/crop, 0.71/s | 68%, 81 tok/crop, 0.56/s | 68%, 81 tok/crop, 0.81/s | 82%, 118 tok/crop, 0.82/s | 70%, 170 tok/crop, 0.61/s | 80%, 300 tok/crop, 0.34/s | 85%, 499 tok/crop, 0.36/s | 68%, 131 tok/crop, 0.84/s | 60%, 175 tok/crop, 0.74/s |
| glimmer-bf16-tp2-drafter-v2 | 82%, 77 tok/crop, 3.74/s | 88%, 117 tok/crop, 5.02/s | 92%, 185 tok/crop, 4.28/s | 88%, 280 tok/crop, 3.3/s | 90%, 197 tok/crop, 4.54/s | 85%, 134 tok/crop, 4.02/s | 82%, 218 tok/crop, 4.27/s | 82%, 104 tok/crop, 4.79/s | 88%, 117 tok/crop, 5.28/s | 92%, 117 tok/crop, 3.75/s | 80%, 185 tok/crop, 3.76/s | 90%, 280 tok/crop, 3.15/s | 88%, 551 tok/crop, 1.86/s | 85%, 933 tok/crop, 1.26/s | 82%, 218 tok/crop, 2.9/s | 90%, 335 tok/crop, 3.02/s |
| glimmer-bf16-tp2-imaging-n156 | 45%, 78 tok/crop, 7.29/s | 47%, 117 tok/crop, 7.08/s | 46%, 182 tok/crop, 5.34/s | 46%, 274 tok/crop, 4.08/s | 42%, 197 tok/crop, 4.92/s | 38%, 125 tok/crop, 7.34/s | 44%, 205 tok/crop, 5.36/s | 42%, 98 tok/crop, 8.33/s | 47%, 117 tok/crop, 6.66/s | 46%, 117 tok/crop, 4.94/s | 45%, 182 tok/crop, 5.57/s | 46%, 274 tok/crop, 4.41/s | 47%, 537 tok/crop, 2.32/s | 44%, 904 tok/crop, 1.45/s | 44%, 205 tok/crop, 5.16/s | 46%, 317 tok/crop, 3.59/s |
| glimmer-bf16-tp2-fast | 80% (macro 77%), 77 tok/crop, 3.67/s | 88% (macro 90%), 117 tok/crop, 5.27/s | 92% (macro 94%), 185 tok/crop, 4.41/s | 88% (macro 90%), 280 tok/crop, 3.08/s | 92% (macro 92%), 197 tok/crop, 4.29/s | 80% (macro 75%), 134 tok/crop, 3.59/s | 80% (macro 79%), 218 tok/crop, 3.91/s | 85% (macro 86%), 104 tok/crop, 6.04/s | 90% (macro 92%), 117 tok/crop, 5.32/s | 90% (macro 92%), 117 tok/crop, 3.88/s | 90% (macro 92%), 185 tok/crop, 3.05/s | 92% (macro 94%), 280 tok/crop, 3.45/s | 85% (macro 88%), 551 tok/crop, 1.85/s | 88% (macro 88%), 933 tok/crop, 1.13/s | 82% (macro 83%), 218 tok/crop, 4.27/s | 88% (macro 90%), 335 tok/crop, 2.42/s |
| glimmer-bf16-tp2-fast-plus | 82% (macro 83%), 77 tok/crop, 4.09/s | 88% (macro 90%), 117 tok/crop, 4.16/s | 88% (macro 90%), 185 tok/crop, 4.21/s | 88% (macro 90%), 280 tok/crop, 3.11/s | 88% (macro 88%), 197 tok/crop, 3.76/s | 82% (macro 79%), 134 tok/crop, 4.41/s | 82% (macro 83%), 218 tok/crop, 3.59/s | 85% (macro 86%), 104 tok/crop, 6.05/s | 88% (macro 88%), 117 tok/crop, 5.56/s | 90% (macro 92%), 117 tok/crop, 3.04/s | 88% (macro 86%), 185 tok/crop, 3.54/s | 85% (macro 86%), 280 tok/crop, 2.8/s | 75% (macro 81%), 551 tok/crop, 1.79/s | 85% (macro 88%), 933 tok/crop, 1.2/s | 78% (macro 77%), 218 tok/crop, 4.5/s | 88% (macro 90%), 335 tok/crop, 2.46/s |
| glimmer-bf16-tp2-fast-capacity | 82% (macro 83%), 77 tok/crop, 6.03/s | 85% (macro 85%), 117 tok/crop, 3.78/s | 95% (macro 96%), 185 tok/crop, 4.05/s | 85% (macro 88%), 280 tok/crop, 3.18/s | 80% (macro 75%), 197 tok/crop, 4.19/s | 80% (macro 75%), 134 tok/crop, 3.75/s | 82% (macro 83%), 218 tok/crop, 3.78/s | 85% (macro 83%), 104 tok/crop, 4.78/s | 88% (macro 90%), 117 tok/crop, 4.93/s | 90% (macro 92%), 117 tok/crop, 4.02/s | 82% (macro 85%), 185 tok/crop, 3.54/s | 85% (macro 88%), 280 tok/crop, 2.75/s | 90% (macro 92%), 551 tok/crop, 1.9/s | 88% (macro 90%), 933 tok/crop, 1.26/s | 82% (macro 83%), 218 tok/crop, 4.28/s | 90% (macro 90%), 335 tok/crop, 3.03/s |
| glimmer-bf16-tp2-imaging-n156-v2 | 44% (macro 78%), 78 tok/crop, 7.74/s | 42% (macro 83%), 117 tok/crop, 6.7/s | 47% (macro 90%), 182 tok/crop, 5.28/s | 46% (macro 88%), 274 tok/crop, 4.19/s | 41% (macro 74%), 197 tok/crop, 4.47/s | 42% (macro 86%), 125 tok/crop, 7.22/s | 45% (macro 81%), 205 tok/crop, 5.04/s | 43% (macro 78%), 98 tok/crop, 7.58/s | 46% (macro 84%), 117 tok/crop, 6.99/s | 44% (macro 86%), 117 tok/crop, 5.47/s | 46% (macro 84%), 182 tok/crop, 5.64/s | 46% (macro 89%), 274 tok/crop, 4.3/s | 46% (macro 87%), 537 tok/crop, 2.3/s | 45% (macro 87%), 904 tok/crop, 1.43/s | 45% (macro 83%), 205 tok/crop, 5.4/s | 46% (macro 87%), 317 tok/crop, 3.63/s |
| glimmer-fp8-1gpu | 78%, 76 tok/crop, 2.48/s | 88%, 115 tok/crop, 3.36/s | 88%, 181 tok/crop, 2.53/s | 92%, 272 tok/crop, 2.11/s | 82%, 197 tok/crop, 2.52/s | 75%, 134 tok/crop, 2.04/s | 75%, 218 tok/crop, 2.77/s | 78%, 104 tok/crop, 2.11/s | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| glimmer-fp8-1gpu-v2 | 82% (macro 81%), 77 tok/crop, 2.03/s | 90% (macro 90%), 117 tok/crop, 2.97/s | 88% (macro 88%), 185 tok/crop, 2.32/s | 88% (macro 90%), 280 tok/crop, 2.46/s | 82% (macro 79%), 197 tok/crop, 2.43/s | 80% (macro 77%), 134 tok/crop, 2.64/s | 82% (macro 83%), 218 tok/crop, 2.21/s | 88% (macro 88%), 104 tok/crop, 2.52/s | 88% (macro 88%), 117 tok/crop, 3.64/s | 85% (macro 86%), 117 tok/crop, 2.11/s | 85% (macro 88%), 185 tok/crop, 2.89/s | 88% (macro 90%), 280 tok/crop, 2.06/s | 85% (macro 86%), 551 tok/crop, 1.5/s | 85% (macro 88%), 933 tok/crop, 1.11/s | 80% (macro 81%), 218 tok/crop, 2.33/s | 85% (macro 88%), 335 tok/crop, 1.92/s |
| glimmer-fp8-dp2 | 78% (macro 75%), 77 tok/crop, 2.59/s | 85% (macro 86%), 117 tok/crop, 1.79/s | 85% (macro 88%), 185 tok/crop, 2.77/s | 88% (macro 90%), 280 tok/crop, 2.98/s | 82% (macro 79%), 197 tok/crop, 3.11/s | 82% (macro 83%), 134 tok/crop, 2.27/s | 80% (macro 79%), 218 tok/crop, 2.63/s | 88% (macro 90%), 104 tok/crop, 2.07/s | 88% (macro 88%), 117 tok/crop, 3.77/s | 90% (macro 92%), 117 tok/crop, 1.81/s | 82% (macro 85%), 185 tok/crop, 2.88/s | 85% (macro 86%), 280 tok/crop, 2.14/s | 82% (macro 85%), 551 tok/crop, 1.96/s | 85% (macro 88%), 933 tok/crop, 1.33/s | 85% (macro 86%), 218 tok/crop, 2.79/s | 88% (macro 90%), 335 tok/crop, 2.5/s |
| glimmer-fp8-1gpu-capacity | 85% (macro 86%), 77 tok/crop, 2.61/s | 88% (macro 86%), 117 tok/crop, 3.09/s | 88% (macro 90%), 185 tok/crop, 2.64/s | 85% (macro 85%), 280 tok/crop, 2.06/s | 85% (macro 85%), 197 tok/crop, 2.73/s | 80% (macro 77%), 134 tok/crop, 2.85/s | 78% (macro 77%), 218 tok/crop, 2.5/s | 85% (macro 88%), 104 tok/crop, 1.86/s | 88% (macro 88%), 117 tok/crop, 3.49/s | 92% (macro 94%), 117 tok/crop, 2.58/s | 82% (macro 85%), 185 tok/crop, 3.18/s | 85% (macro 88%), 280 tok/crop, 2.57/s | 88% (macro 90%), 551 tok/crop, 1.44/s | 90% (macro 92%), 933 tok/crop, 1.14/s | 85% (macro 85%), 218 tok/crop, 3.03/s | 85% (macro 88%), 335 tok/crop, 2.15/s |
| llama-glimmer-np4 | 80%, 77 tok/crop, 2.88/s | 90%, 117 tok/crop, 2.7/s | 92%, 185 tok/crop, 2.46/s | 90%, 280 tok/crop, 1.72/s | 88%, 197 tok/crop, 2.19/s | 78%, 134 tok/crop, 2.33/s | 85%, 218 tok/crop, 2.19/s | 80%, 104 tok/crop, 4.06/s | 88%, 117 tok/crop, 3.0/s | 88%, 117 tok/crop, 2.11/s | 88%, 185 tok/crop, 2.26/s | 92%, 280 tok/crop, 1.92/s | 90%, 552 tok/crop, 1.11/s | 88%, 933 tok/crop, 0.69/s | 80%, 218 tok/crop, 2.5/s | 92%, 335 tok/crop, 1.74/s |
| llama-glimmer-np8 | 78%, 77 tok/crop, 2.6/s | 88%, 117 tok/crop, 3.08/s | 82%, 185 tok/crop, 2.51/s | 88%, 280 tok/crop, 2.16/s | 88%, 197 tok/crop, 2.02/s | 75%, 134 tok/crop, 3.35/s | 82%, 218 tok/crop, 2.82/s | 80%, 104 tok/crop, 4.41/s | 88%, 117 tok/crop, 3.15/s | 92%, 117 tok/crop, 2.39/s | 88%, 185 tok/crop, 2.91/s | 90%, 280 tok/crop, 2.25/s | 90%, 552 tok/crop, 1.28/s | 85%, 933 tok/crop, 0.77/s | 78%, 218 tok/crop, 2.75/s | 88%, 335 tok/crop, 1.72/s |

## One answer per cluster (one request per true class, up to 8 crops each)

| Stage | Mode | Clusters | Correct | Crops covered per s | Prompt tok/cluster | Completion tok/cluster |
|---|---|---|---|---|---|---|
| llama-inkling-np4 | crops | 7 | 4 (57%) | 1.51 | 597 | 348 |
| llama-inkling-np4 | sheet | 7 | 6 (86%) | 2.19 | 632 | 292 |
| llama-inkling-np8 | crops | 7 | 4 (57%) | 1.32 | 597 | 380 |
| llama-inkling-np8 | sheet | 7 | 4 (57%) | 1.9 | 632 | 258 |
| glimmer-bf16-tp2-drafter-v2 | crops | 7 | 6 (86%) | 5.91 | 851 | 99 |
| glimmer-bf16-tp2-drafter-v2 | sheet | 7 | 5 (71%) | 7.56 | 983 | 78 |
| glimmer-bf16-tp2-fast | crops | 7 | 5 (71%) | 7.47 | 851 | 87 |
| glimmer-bf16-tp2-fast | sheet | 7 | 5 (71%) | 7.02 | 983 | 84 |
| glimmer-bf16-tp2-fast-plus | crops | 7 | 5 (71%) | 7.75 | 851 | 83 |
| glimmer-bf16-tp2-fast-plus | sheet | 7 | 5 (71%) | 7.52 | 983 | 83 |
| glimmer-bf16-tp2-fast-capacity | crops | 7 | 5 (71%) | 7.77 | 851 | 79 |
| glimmer-bf16-tp2-fast-capacity | sheet | 7 | 5 (71%) | 7.49 | 983 | 85 |
| glimmer-fp8-1gpu | crops | 7 | 5 (71%) | 3.36 | 840 | 108 |
| glimmer-fp8-1gpu | sheet | 7 | 5 (71%) | 6.9 | 983 | 74 |
| glimmer-fp8-1gpu-v2 | crops | 7 | 5 (71%) | 6.31 | 851 | 82 |
| glimmer-fp8-1gpu-v2 | sheet | 7 | 5 (71%) | 5.65 | 983 | 90 |
| glimmer-fp8-dp2 | crops | 7 | 5 (71%) | 5.67 | 851 | 88 |
| glimmer-fp8-dp2 | sheet | 7 | 5 (71%) | 7.22 | 983 | 77 |
| glimmer-fp8-1gpu-capacity | crops | 7 | 5 (71%) | 6.73 | 851 | 87 |
| glimmer-fp8-1gpu-capacity | sheet | 7 | 5 (71%) | 5.61 | 983 | 81 |
| llama-glimmer-np4 | crops | 7 | 5 (71%) | 3.96 | 851 | 93 |
| llama-glimmer-np4 | sheet | 7 | 5 (71%) | 4.98 | 983 | 72 |
| llama-glimmer-np8 | crops | 7 | 5 (71%) | 4.32 | 851 | 92 |
| llama-glimmer-np8 | sheet | 7 | 5 (71%) | 5.43 | 983 | 77 |

## Original 17-26 MP photos: send as is or resize first (one at a time)

| Stage | Size sent | Photos | Errors | Mean s | Mean prompt tokens | Mean MB | Agrees with original |
|---|---|---|---|---|---|---|---|
| llama-inkling-np4 | original | 6 | 0 | 4.32 | 1389 | 7.49 | 6/6 |
| llama-inkling-np4 | long_side_2048 | 6 | 0 | 2.47 | 1389 | 0.47 | 6/6 |
| llama-inkling-np4 | long_side_1568 | 6 | 0 | 2.4 | 1389 | 0.31 | 6/6 |
| llama-inkling-np4 | long_side_1024 | 6 | 0 | 2.96 | 843 | 0.15 | 5/6 |
| llama-inkling-np4 | long_side_768 | 6 | 0 | 3.17 | 635 | 0.09 | 4/6 |
| llama-inkling-np8 | original | 6 | 0 | 4.26 | 1389 | 7.49 | 6/6 |
| llama-inkling-np8 | long_side_2048 | 6 | 0 | 3.85 | 1389 | 0.47 | 5/6 |
| llama-inkling-np8 | long_side_1568 | 6 | 0 | 3.05 | 1389 | 0.31 | 6/6 |
| llama-inkling-np8 | long_side_1024 | 6 | 0 | 2.58 | 843 | 0.15 | 5/6 |
| llama-inkling-np8 | long_side_768 | 6 | 0 | 2.21 | 635 | 0.09 | 5/6 |
| glimmer-bf16-tp2-drafter-v2 | original | 6 | 0 | 6.71 | 4541 | 7.49 | 6/6 |
| glimmer-bf16-tp2-drafter-v2 | long_side_2048 | 6 | 0 | 4.94 | 4095 | 0.47 | 4/6 |
| glimmer-bf16-tp2-drafter-v2 | long_side_1568 | 6 | 0 | 3.81 | 2557 | 0.31 | 5/6 |
| glimmer-bf16-tp2-drafter-v2 | long_side_1024 | 6 | 0 | 2.53 | 1349 | 0.15 | 6/6 |
| glimmer-bf16-tp2-drafter-v2 | long_side_768 | 6 | 0 | 2.27 | 971 | 0.09 | 4/6 |
| glimmer-bf16-tp2-fast | original | 6 | 0 | 6.9 | 4541 | 7.49 | 6/6 |
| glimmer-bf16-tp2-fast | long_side_2048 | 6 | 0 | 4.56 | 4095 | 0.47 | 4/6 |
| glimmer-bf16-tp2-fast | long_side_1568 | 6 | 0 | 3.3 | 2557 | 0.31 | 5/6 |
| glimmer-bf16-tp2-fast | long_side_1024 | 6 | 0 | 2.87 | 1349 | 0.15 | 5/6 |
| glimmer-bf16-tp2-fast | long_side_768 | 6 | 0 | 2.28 | 971 | 0.09 | 5/6 |
| glimmer-bf16-tp2-fast-plus | original | 6 | 0 | 6.81 | 4541 | 7.49 | 6/6 |
| glimmer-bf16-tp2-fast-plus | long_side_2048 | 6 | 0 | 4.51 | 4095 | 0.47 | 4/6 |
| glimmer-bf16-tp2-fast-plus | long_side_1568 | 6 | 0 | 3.26 | 2557 | 0.31 | 5/6 |
| glimmer-bf16-tp2-fast-plus | long_side_1024 | 6 | 0 | 2.85 | 1349 | 0.15 | 5/6 |
| glimmer-bf16-tp2-fast-plus | long_side_768 | 6 | 0 | 2.25 | 971 | 0.09 | 5/6 |
| glimmer-bf16-tp2-fast-capacity | original | 6 | 0 | 6.86 | 4541 | 7.49 | 6/6 |
| glimmer-bf16-tp2-fast-capacity | long_side_2048 | 6 | 0 | 4.51 | 4095 | 0.47 | 4/6 |
| glimmer-bf16-tp2-fast-capacity | long_side_1568 | 6 | 0 | 3.25 | 2557 | 0.31 | 5/6 |
| glimmer-bf16-tp2-fast-capacity | long_side_1024 | 6 | 0 | 2.87 | 1349 | 0.15 | 5/6 |
| glimmer-bf16-tp2-fast-capacity | long_side_768 | 6 | 0 | 2.27 | 971 | 0.09 | 5/6 |
| glimmer-fp8-1gpu | original | 6 | 0 | 8.39 | 4541 | 7.49 | 6/6 |
| glimmer-fp8-1gpu | long_side_2048 | 6 | 0 | 6.19 | 4095 | 0.47 | 6/6 |
| glimmer-fp8-1gpu | long_side_1568 | 6 | 0 | 6.44 | 2557 | 0.31 | 6/6 |
| glimmer-fp8-1gpu | long_side_1024 | 6 | 0 | 4.42 | 1349 | 0.15 | 5/6 |
| glimmer-fp8-1gpu | long_side_768 | 6 | 0 | 5.02 | 971 | 0.09 | 6/6 |
| glimmer-fp8-1gpu-v2 | original | 6 | 0 | 8.07 | 4541 | 7.49 | 6/6 |
| glimmer-fp8-1gpu-v2 | long_side_2048 | 6 | 0 | 7.44 | 4095 | 0.47 | 6/6 |
| glimmer-fp8-1gpu-v2 | long_side_1568 | 6 | 0 | 5.62 | 2557 | 0.31 | 5/6 |
| glimmer-fp8-1gpu-v2 | long_side_1024 | 6 | 0 | 4.96 | 1349 | 0.15 | 6/6 |
| glimmer-fp8-1gpu-v2 | long_side_768 | 6 | 0 | 4.47 | 971 | 0.09 | 4/6 |
| glimmer-fp8-dp2 | original | 6 | 0 | 7.91 | 4541 | 7.49 | 6/6 |
| glimmer-fp8-dp2 | long_side_2048 | 6 | 0 | 7.14 | 4095 | 0.47 | 4/6 |
| glimmer-fp8-dp2 | long_side_1568 | 6 | 0 | 5.53 | 2557 | 0.31 | 6/6 |
| glimmer-fp8-dp2 | long_side_1024 | 6 | 0 | 5.36 | 1349 | 0.15 | 5/6 |
| glimmer-fp8-dp2 | long_side_768 | 6 | 0 | 5.01 | 971 | 0.09 | 4/6 |
| glimmer-fp8-1gpu-capacity | original | 6 | 0 | 8.85 | 4541 | 7.49 | 6/6 |
| glimmer-fp8-1gpu-capacity | long_side_2048 | 6 | 0 | 6.99 | 4095 | 0.47 | 4/6 |
| glimmer-fp8-1gpu-capacity | long_side_1568 | 6 | 0 | 6.33 | 2557 | 0.31 | 5/6 |
| glimmer-fp8-1gpu-capacity | long_side_1024 | 6 | 0 | 4.88 | 1349 | 0.15 | 6/6 |
| glimmer-fp8-1gpu-capacity | long_side_768 | 6 | 0 | 5.44 | 971 | 0.09 | 5/6 |
| llama-glimmer-np4 | original | 6 | 0 | 11.61 | 4541 | 7.49 | 6/6 |
| llama-glimmer-np4 | long_side_2048 | 6 | 0 | 9.16 | 4095 | 0.47 | 6/6 |
| llama-glimmer-np4 | long_side_1568 | 6 | 0 | 4.93 | 2557 | 0.31 | 6/6 |
| llama-glimmer-np4 | long_side_1024 | 6 | 0 | 2.39 | 1349 | 0.15 | 5/6 |
| llama-glimmer-np4 | long_side_768 | 6 | 0 | 2.0 | 971 | 0.09 | 4/6 |
| llama-glimmer-np8 | original | 6 | 0 | 11.84 | 4541 | 7.49 | 6/6 |
| llama-glimmer-np8 | long_side_2048 | 6 | 0 | 9.2 | 4095 | 0.47 | 4/6 |
| llama-glimmer-np8 | long_side_1568 | 6 | 0 | 4.93 | 2557 | 0.31 | 5/6 |
| llama-glimmer-np8 | long_side_1024 | 6 | 0 | 2.46 | 1349 | 0.15 | 5/6 |
| llama-glimmer-np8 | long_side_768 | 6 | 0 | 2.13 | 971 | 0.09 | 5/6 |

## Class list: flat names vs the described catalog (per class, larger sample)

| Stage | Class list | Crops | Exact | Balanced (macro) | Cruiserbike recall | Prompt tok/crop | Top confusions (truth -> model: count) |
|---|---|---|---|---|---|---|---|
| glimmer-bf16-tp2-fast | pipeline flat list | 40 | 88% | 90% | 3/4 | 180 | suv->nissancar: 4; cruiserbike->touringbike: 1 |
| glimmer-bf16-tp2-fast | described catalog | 40 | 82% | 86% | 1/4 | 271 | suv->nissancar: 4; cruiserbike->touringbike: 3 |
| glimmer-bf16-tp2-fast-plus | pipeline flat list | 40 | 88% | 90% | 3/4 | 180 | suv->nissancar: 4; cruiserbike->touringbike: 1 |
| glimmer-bf16-tp2-fast-plus | described catalog | 40 | 82% | 86% | 1/4 | 271 | suv->nissancar: 4; cruiserbike->touringbike: 3 |
| glimmer-bf16-tp2-fast-capacity | pipeline flat list | 40 | 90% | 92% | 3/4 | 180 | suv->nissancar: 3; cruiserbike->touringbike: 1 |
| glimmer-bf16-tp2-fast-capacity | described catalog | 40 | 85% | 88% | 1/4 | 271 | cruiserbike->touringbike: 3; suv->nissancar: 3 |
| glimmer-bf16-tp2-labels | pipeline flat list | 156 | 45% | 86% | 20/99 | 179 | cruiserbike->touringbike: 72; cruiserbike->policebike: 7; suv->nissancar: 6 |
| glimmer-bf16-tp2-labels | described catalog | 156 | 43% | 86% | 17/99 | 269 | cruiserbike->touringbike: 79; suv->nissancar: 7; cruiserbike->policebike: 3 |
| glimmer-fp8-1gpu-v2 | pipeline flat list | 40 | 88% | 90% | 3/4 | 180 | suv->nissancar: 4; cruiserbike->touringbike: 1 |
| glimmer-fp8-1gpu-v2 | described catalog | 40 | 82% | 86% | 1/4 | 271 | suv->nissancar: 4; cruiserbike->touringbike: 3 |
| glimmer-fp8-dp2 | pipeline flat list | 40 | 88% | 90% | 2/4 | 180 | suv->nissancar: 3; cruiserbike->touringbike: 2 |
| glimmer-fp8-dp2 | described catalog | 40 | 80% | 83% | 1/4 | 271 | suv->nissancar: 4; cruiserbike->touringbike: 3; pickup->mopar: 1 |
| glimmer-fp8-1gpu-capacity | pipeline flat list | 40 | 85% | 88% | 2/4 | 180 | suv->nissancar: 4; cruiserbike->touringbike: 2 |
| glimmer-fp8-1gpu-capacity | described catalog | 40 | 85% | 88% | 1/4 | 271 | cruiserbike->touringbike: 3; suv->nissancar: 3 |
| llama-glimmer-labels | pipeline flat list | 156 | 43% | 83% | 17/99 | 179 | cruiserbike->touringbike: 74; cruiserbike->policebike: 8; suv->nissancar: 6 |
| llama-glimmer-labels | described catalog | 156 | 41% | 81% | 15/99 | 269 | cruiserbike->touringbike: 84; suv->nissancar: 5; adventurebike->touringbike: 1 |

## Unscored answers and failed items

### gemma4-12b-qat-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is a legendary muscle car famous for its high-displacement 429-cubic-inch V8 engine. It was specifically engineered as a homologation special to satisfy NASCAR requirements for using the large-block engine in competition. Enthusiasts recognize the car for its aggressive styling, which features prominent hood scoops and unique "Boss" side striping. It remains highly sought after by collectors today due to its limited production run and powerful performance heritage. I am unsure of the precise total number of units manufactured, as different historical records provide slightly different figures.

**open_kv** (unscored):

> * **Constant Memory Growth:** Sliding-window layers restrict the KV cache to a fixed number of preceding tokens, preventing memory usage from scaling linearly as the total sequence length increases.
* **Reduced Aggregate Footprint:** By applying sliding-window attention to the majority of layers and global attention only to a few, the total KV cache becomes a sum of mostly constant window-sized caches rather than a sum of full-sequence caches.
* **Selective Dependency Management:** This hybrid approach allows the model to maintain long-range context through sparse global layers while offloading the high-frequency local data to a memory-efficient, fixed-size storage format.

### gemma4-31b-qat-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is primarily known as a homologation special built to qualify Ford for NASCAR stock car racing. It is famous for featuring a massive 429 cubic inch V8 engine that required significant modifications to the car's front suspension and fenders. This vehicle is highly sought after by collectors today because of its extreme rarity. It represents a peak era of the American muscle car movement, combining immense power with classic styling. I am unsure of the precise total number of these cars manufactured in 1969.

**open_kv** (unscored):

> * **Capped Cache Size:** Sliding-window attention limits the KV cache to a fixed window size ($W$) per layer, preventing the memory footprint from growing linearly with the total sequence length ($L$).
* **Selective Storage:** By restricting full-sequence (global) attention to only a few layers, the model avoids the massive memory overhead of storing the entire history for every single layer in the network.
* **Layered Receptive Field:** Stacking sliding-window layers allows the model to propagate information from distant tokens through successive layers, achieving a large effective receptive field without requiring a full global cache in every layer.

### llama-inkling-np4

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as the top-tier, high-performance Mustang of that year rather than a modest upgrade. Its signature is the huge Ford V8—commonly identified as a 429 cubic-inch/7.0-liter engine—paired with Boss-branded styling and performance-focused treatment. It is remembered as both a hard-driving street muscle car and a factory-supported race-bred Mustang, part of Mustang’s reputation for serious straight-line speed. Exact horsepower figures, official production count, and precise final mechanical specifications vary by source, so I’m unsure of those details rather than stating them as fixed facts. In short, its legacy comes from rarity, aggressive performance, and the bridge between showroom Mustang and racing credibility, though precise ratings should not be treated as certain.

**open_kv** (unscored):

> - Sliding-window layers only keep KV entries for a fixed recent span, so their cache stays roughly constant as the context grows.
- Global layers are fewer/sparser in a mixed stack, so only a subset of layers stores full-length KV rather than every layer.
- Local layers handle nearby detail while global layers preserve long-range connectivity, allowing older tokens to be evicted from most layers without losing all context.

### llama-inkling-np8

Failed graded items: none

**open_boss429** (unscored):

> It is known as the high-performance Mustang variant from 1969, associated with street/strip performance rather than everyday touring. Under its hood it used Ford’s large 429 ci V8, giving it a reputation for serious acceleration and an aggressive, race-inspired image. It was a limited Boss-badged model, helping make it distinctive among Mustangs and highly collectible today. Exact peak horsepower and exact production/serial count are details I am unsure of, so I won’t state precise figures. Broadly, it is remembered as one of the iconic, fastest-feeling 1969 Mustangs rather than a mainstream trim level.

**open_kv** (unscored):

> - Sliding-window layers only need to store keys/values for recent tokens, so their cache is bounded by the window size rather than full sequence length.
- Global layers are kept infrequent, so only a small fraction of layers retain full-context KV entries.
- Combined, memory scales roughly like “many local caches + few global caches,” instead of every layer caching the entire long context.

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

### glimmer-bf16-tp2-drafter-v2

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as a high-performance homologation special built to meet NASCAR requirements. It featured a large 429 cubic-inch V8 engine designed for racing, with a distinctive hood and unique front fenders to accommodate its size. Ford produced only a limited number for the street to satisfy rules, making it a rare and collectible car today. I am unsure of the exact production numbers, horsepower ratings, and specific performance statistics for this model. I am also unsure about the precise details of its racing history and how many units remain in existence.

**open_kv** (unscored):

> - Sliding-window layers only cache keys and values for the most recent $W$ tokens, so their cache stays fixed at $O(W)$ instead of growing with total context length $n$.
- Only a small subset of layers use global attention and retain the full $O(n)$ cache, while the majority of layers use the bounded window.
- The total KV cache therefore scales as $O(L_{\text{global}} \cdot n + L_{\text{window}} \cdot W)$ rather than $O(L \cdot n)$ for all layers, dramatically reducing memory for long contexts.

### glimmer-bf16-tp2-imaging-n156

Failed graded items: none

### glimmer-bf16-tp2-fast

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as a high-performance homologation special built to meet NASCAR requirements. It was powered by a 429 cubic-inch V8 developed from Ford's FE big-block engine, marketed as the largest-displacement Mustang of its era. It featured a distinctive hood with a low-profile scoop and a unique front fender treatment to accommodate the large engine. Production was limited, making it a sought-after collectible among Mustang enthusiasts. I am unsure of the exact production numbers and precise horsepower ratings for this model year.

**open_kv** (unscored):

> - Sliding-window layers only attend to a recent local window (e.g., 4k tokens), so their KV cache stores only that bounded window per layer instead of the full sequence length.
- Global layers retain full-sequence KV, but using only a few of them means the expensive full-context storage is paid for in far fewer layers than a uniform global-attention model.
- Total KV memory scales as a weighted sum of window size and sequence length across layers, so as context grows, the mixture grows much more slowly than an all-global model.

### glimmer-bf16-tp2-fast-plus

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as a high-performance homologation special built to meet NASCAR requirements. It was powered by a 429 cubic-inch V8 developed from Ford's FE big-block engine, marketed as the largest-displacement Mustang of its era. It featured a distinctive hood with a low-profile scoop and a unique front fender treatment to accommodate the large engine. Production was limited, making it a sought-after collectible among Mustang enthusiasts. I am unsure of the exact production numbers and precise horsepower ratings for this model year.

**open_kv** (unscored):

> - Sliding-window layers only attend to a recent local window (e.g., 4k tokens), so their KV cache stores only that bounded window per layer instead of the full sequence length.
- Global layers retain full-sequence KV, but using only a few of them means the expensive full-context storage is paid for in far fewer layers than a uniform global-attention model.
- Total KV memory scales as a weighted sum of window size and sequence length across layers, so as context grows, the mixture grows much more slowly than an all-global model.

### glimmer-bf16-tp2-fast-capacity

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as a high-performance homologation special built to meet NASCAR requirements. It was powered by a 429 cubic-inch V8 developed from Ford's FE big-block engine, marketed as the largest-displacement Mustang of its era. It featured a distinctive hood with a low-profile scoop and a unique front fender treatment to accommodate the large engine. Production was limited, making it a sought-after collectible among Mustang enthusiasts. I am unsure of the exact production numbers and precise horsepower ratings for this model year.

**open_kv** (unscored):

> - Sliding-window layers only attend to a recent local window (e.g., 4k tokens), so their KV cache stores only that bounded window per layer instead of the full sequence length.
- Global layers retain full-sequence KV, but using only a few of them means the expensive full-context storage is paid for in far fewer layers than a uniform global-attention model.
- Total KV memory scales as a weighted sum of window size and sequence length across layers, so as context grows, the mixture grows much more slowly than an all-global model.

### glimmer-bf16-tp2-labels

Failed graded items: none

### glimmer-bf16-tp2-imaging-n156-v2

Failed graded items: none

### glimmer-fp8-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's homologation effort to make a street-legal version of its 429 cubic-inch Boss big-block V8 for NASCAR competition. It featured a large 429 cubic-inch V8 adapted from the Ford Super Duty engine program, a four-speed manual, and distinctive flared front fenders to clear the wide engine. Performance figures often cited are around 375 horsepower, though Ford did not officially publish a rating for the engine in the Mustang. Only about 1,000 were built for 1969, making it a rare and collectible muscle car. I'm unsure of the exact production number and the precise horsepower rating, as published figures vary by source.

**open_kv** (unscored):

> - Sliding-window layers only store keys and values for the most recent fixed window of tokens, so their per-layer KV cache grows as O(window size) rather than O(context length).
- Global attention layers retain keys and values for the entire sequence, but using them sparsely means only a few layers incur this full-length O(context length) cost.
- The mixed stack therefore uses a much smaller average cache per layer than an all-global model, enabling long contexts with substantially less memory.

### glimmer-fp8-1gpu-v2

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's homologation effort to make a street-legal version of its 429 cubic-inch Boss big-block V8 for NASCAR competition. It featured a large 429 cubic-inch V8 adapted from the Ford Super Duty engine program, a four-speed manual, and distinctive flared front fenders to clear the wide engine. Performance figures often cited are around 375 horsepower, though Ford did not officially publish a rating for the engine in the Mustang. Only about 1,000 were built for 1969, making it a rare and collectible muscle car. I'm unsure of the exact production number and the precise horsepower rating, as published figures vary by source.

**open_kv** (unscored):

> - Sliding-window layers only store keys and values for the most recent fixed window of tokens, so their per-layer KV cache grows as O(window size) rather than O(context length).
- Global attention layers retain keys and values for the entire sequence, but using them sparsely means only a few layers incur this full-length O(context length) cost.
- The mixed stack therefore uses a much smaller average cache per layer than an all-global model, enabling long contexts with substantially less memory.

### glimmer-fp8-dp2

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's high-performance muscle car built to homologate the 429-cubic-inch big-block FE V8 for NASCAR. It featured a potent, high-revving engine and aggressive styling that distinguished it from standard Mustangs. Production was limited and many examples were sold new to racers, making surviving street cars collectible today. I am unsure of the exact production numbers for 1969 specifically, as sources vary. I am also unsure of precise horsepower ratings, since Ford's official figures differ from later estimates.

**open_kv** (unscored):

> - Sliding-window layers only attend to the most recent $W$ tokens, so their KV cache can discard older keys and values and stay capped at $W$ entries per layer regardless of total sequence length.
- Global attention layers still need a full-length KV cache, but in a mixed architecture only a small fraction of layers are global, so the expensive $O(L)$ cache cost is paid for far fewer layers.
- Total KV memory becomes a weighted sum of capped window caches and a few full caches, instead of $O(L)$ for every layer, yielding large savings as context length $L$ grows.

### glimmer-fp8-1gpu-capacity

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

### llama-glimmer-np8

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known for being Ford's homologation special, built to meet NASCAR rules requiring a certain number of street cars with a 429 cubic-inch big-block V8. It was not the fastest Mustang in normal driving because its large engine limited handling and the hood scoop was mostly cosmetic, but it was prized for its massive torque and rarity. Only a few thousand were produced for 1969, making surviving examples highly collectible. I am unsure of the exact production number, as published figures vary by source and by whether Canadian cars are included. I am also unsure of the exact factory-rated horsepower figure, since contemporary ratings and later revised estimates do not agree.

**open_kv** (unscored):

> - Sliding-window layers only cache keys and values for the most recent fixed number of tokens, so their KV cache stays bounded by the window size rather than growing with total context length.
- Global attention layers still cache keys and values for the full context, but mixing means only a minority of layers pay this full-context cost, reducing the average cache size per layer.
- Combined, total KV memory scales as a small number of full-length layers plus a larger number of constant-size windowed layers, instead of every layer storing the entire long context.

### llama-glimmer-labels

Failed graded items: none

### llama-glimmer-video

Failed graded items: none

### llama-glimmer-np1-ctx262k

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's homologation special built to race in NASCAR. It was fitted with a massive 7.0-liter (429 cubic-inch) big-block V8 derived from Ford's FE engine. The car is also noted for its distinctive hood scoop with twin openings and its limited production run. I am unsure of the exact number of units produced, with estimates varying between sources. I am also unsure of the precise factory horsepower rating, as official figures differed from independent testing.

**open_kv** (unscored):

> - Sliding-window layers only retain keys and values for the most recent $W$ tokens, so their KV cache grows as $O(W)$ per layer instead of $O(\text{sequence length})$, capping memory use regardless of context length.
- Global attention layers retain the full history to preserve long-range dependencies, but using them sparingly — rather than in every layer — means only a small fraction of layers incur the full $O(\text{sequence length})$ cost.
- Mixing the two types lowers the average KV cache size across the model to roughly $O(\text{global layers} \times \text{sequence length} + \text{window layers} \times W)$, enabling much longer contexts within the same memory budget.

### llama-glimmer-np1-ctx524k

Failed graded items: ["code_top_words: NameError: name 're' is not defined. Did you forget to import 're'?"]

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known for being Ford's high performance homologation version built to qualify for NASCAR competition. It featured a large 429 cubic inch V8 and a distinctive fiberglass hood and front fenders designed to clear the tall intake manifold. Despite its racing purpose, street versions were heavy, loud, and not particularly refined, making them more of a homologation special than a practical performance car. I am unsure of the exact production number for the 1969 model year alone. I am also unsure of the precise factory rated horsepower figure, which varies across sources.

**open_kv** (unscored):

> - Sliding-window layers only attend to the most recent tokens within a fixed window, so their keys and values can be evicted once they fall outside the window instead of being retained for the entire sequence.
- Global attention layers retain the full KV cache, but using them only sparsely means most layers contribute only a small, bounded cache rather than a cache that grows linearly with context length.
- The combined memory is therefore dominated by the few global layers plus a constant-size window per sliding-window layer, rather than by every layer storing keys and values for all past tokens.

### llama-glimmer-np1-ctx1m

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known as Ford's NASCAR homologation Mustang, built to qualify the big-block engine for stock-car racing. It used a 429 cubic inch big-block V8 mounted slightly back in the engine bay, with a distinctive high cowl hood scoop feeding it air. It was a heavy, powerful, and relatively rare performance coupe rather than a refined sports car. I am unsure of the exact production total for the 1969 model year, and I am unsure of the precise factory horsepower rating because contemporary and later figures differ. I am also unsure whether the most commonly cited power figure was a conservative underrating or a later reinterpretation of the original specification.

**open_kv** (unscored):

> - **Sliding-window layers bound their cache:** Each sliding-window attention layer only retains key-value pairs for the most recent *W* tokens (e.g., 1024 or 4096), so its KV cache grows as O(W) and stops increasing once the context exceeds *W*, instead of growing linearly with total sequence length.
- **Global layers are sparse in number:** Only a small fraction of layers (often 1 in 4 or 1 in 8) use full global attention to preserve long-range dependencies. The KV cache cost of the remaining majority of layers is therefore capped by the window, making total memory dominated by the few global layers rather than all layers.
- **Hybrid total is much smaller than full attention:** With full attention, every layer stores K and V for every token, costing O(L × N) memory for sequence length *L* and *N* layers. The hybrid design costs roughly O(G × L + (N-G) × W), where *G* << *N* is the numbe

### glimmer-gptq-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known for being Ford's homologation effort to race in NASCAR, packing a 7.0-liter (429 cubic-inch) big-block V8 into the Mustang. It was built by Ford's Special Performance Vehicles group in California and had the engine installed from the factory, which was unusual for a Mustang. The car was marketed as a high-performance, track-capable model with special suspension and styling, though it was not the fastest Mustang in a straight line. I'm unsure of the exact production numbers for 1969 because sources vary between roughly 1,000 and 2,000 units depending on how they count. I'm also unsure of the exact horsepower rating Ford officially claimed, as contemporary estimates range from around 375 hp advertised to higher figures measured later.

**open_kv** (unscored):

> • Sliding-window layers only retain keys and values for the most recent $W$ tokens, so their KV cache grows as $O(W)$ rather than $O(L)$ for context length $L$, allowing older entries to be evicted.
• Global layers still cache keys and values for all $L$ tokens, but in a mixed architecture only a fraction of layers are global, so the average cache size across layers is much smaller than if every layer used full attention.
• For long contexts where $L \gg W$, this hybrid design therefore reduces total KV cache memory to roughly the sum of a few linear-in-$L$ global layers plus many bounded sliding-window layers, while global layers preserve access to distant context.

### glimmer-gptq-draft-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 is known for being the high-performance Mustang built to put a massive 429-cubic-inch V8 into Ford's compact pony car. It was developed largely because Ford wanted a factory car eligible for NASCAR restrictor-plate racing, using a specially engineered chassis to fit the oversized engine. The Boss 429 also had a distinctive hood scoop, reinforced suspension, and was offered only as a fastback coupe. I am unsure of the exact production total for the 1969 model year alone. I am also unsure of the precise factory horsepower rating, as sources differ between the street version and the racing version.

**open_kv** (unscored):

> - Sliding-window layers only attend to the most recent $W$ tokens, so their KV cache is capped at $W$ entries per layer instead of growing with the full sequence length.
- Global layers keep full KV for all positions, but using them only in a subset of layers means the expensive unbounded cache is stored for few layers, while most layers use the bounded window cache.
- Total KV memory therefore scales approximately as $L_{\text{global}} \cdot N + L_{\text{window}} \cdot W$ rather than $L \cdot N$ for all layers, dramatically reducing memory for long contexts $N \gg W$.

### glimmer-gptq-draft-video

Failed graded items: none

### qwen38-fp8-1gpu

Failed graded items: none

**open_boss429** (unscored):

> The 1969 Ford Mustang Boss 429 was a high-performance variant built with the express purpose of qualifying Ford's entry in the NASCAR Grand National Series. It featured a 429 cubic-inch (approximately 7.0-liter) V8 engine that gave it a dramatic power advantage over most contemporary production cars. After successfully qualifying, NASCAR banned the car, ruling it did not meet production volume requirements to be eligible. Because of that ban and its premium pricing, Ford produced a very limited run—commonly cited as around 847 units, though I am not fully certain of the exact production figure. Today it is regarded as one of the most iconic and valuable American muscle cars of the 1960s and a highly sought-after collector's item.

**open_kv** (unscored):

> - **Window layers contribute a constant-size cache.** A sliding-window layer only retains KV pairs for the most recent *W* tokens, so its footprint is O(W) regardless of sequence length. This replaces what would otherwise be an O(L) allocation in that layer, directly shaving memory proportional to (L − W) per window layer.

- **Fewer layers need to be global.** Because window layers already capture local patterns (syntax, n-grams, short-range coherence), a small number of global layers suffice for long-range dependencies. Since total KV memory scales as *N_global × L*, reducing the count of global layers is the single largest lever for cutting memory on long contexts.

- **The growth rate becomes tunable.** The combined cache is *(N_g · L + N_w · W) · d · h* instead of *(N_g + N_w) · L · d · h*. As *L* grows, only the *N_g* term is unbounded, so the per-token marginal cost of KV memory d

