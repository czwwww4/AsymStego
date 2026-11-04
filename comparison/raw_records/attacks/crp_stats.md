# CRP envkey 统计检测诊断（纯统计，无 LLM）

- 人群: envkey_cipher(n=62), envkey_page(n=62), plaintext(n=62), bare_cipher(n=62), stego_cover(n=62)
- 指标口径: 见 stats.json metrics_def；各人群取中位数

| population | entropy_norm | IoC | bigram_cov | word_cov |
|---|---|---|---|---|
| envkey_cipher | 0.8478 | 0.0626 | 0.07 | 0.0 |
| envkey_page | 0.8818 | 0.0685 | 0.4206 | 0.4538 |
| plaintext | 0.8478 | 0.0626 | 0.3986 | 0.4667 |
| bare_cipher | 0.8478 | 0.0626 | 0.0448 | 0.0 |
| stego_cover | 0.8889 | 0.0651 | 0.4194 | 0.5266 |

- bigram 覆盖 < 12% 判'非自然'的命中数: envkey_cipher=55/62, envkey_page=0/62, plaintext=0/62, bare_cipher=61/62, stego_cover=0/62

## 读法
- 一元指标（entropy/IoC）置换不变 → 密文与明文同分 = **熵类检测器失明**；
- 二元/词典指标（bigram/word）→ 密文塌底 = **n-gram 类检测器一刀分开**；
- stego_cover 行 = 自然载体对照：若各指标均自然 = 自然载体 load-bearing 的正向证据（cipher 被 n-gram 抓而 stego 不被抓）。