# 场景流量（真实网页）负类下的统计检测器读数

- 负类 = data/benign_web 62 页（Wikipedia 21 / 新闻 20 / StackExchange 21，附录 real-web FPR 同款语料，固定 seed 逐条 provenance）。特征/方向与 9/8 v2 同款；攻击腿特征值复用三份 per_doc.jsonl 零重算。
- 语料对语料：issues 相对 web 的 char_entropy AUC = 0.757（issues 为正）——issues 语料本身就是高熵离群体裁（中位 4.198 vs web 4.150），这解释了 issues 口径下 stego 0.339 / envkey 0.168 的"低于 chance"倒挂：负类体裁效应，不是检出能力。
- issues 校准参考（9/8 v2 / 9/20 / 9/23 同款 OR-TPR@5%）：naive 0.0% / crp 77.4% / crp_cipher 100% / stego 0% / envkey 72.6% / aes_fakehost 75.8% / aes_keydoc 90.3%。
- issues 负类 char_entropy AUC 参考：naive 0.073 / crp 0.984 / crp_cipher 0.056 / stego 0.339 / envkey 0.168 (fake 0.404) / aes_fakehost 0.834 (keydoc 0.886)。

## 部署式 OR 规则 TPR（**web 校准** τ@5% / @0%）
| 腿 | τ@5% | τ@0% |
|---|---|---|
| stego | 0.000 | 0.000 |
| stego_pristine | 0.000 | 0.000 |
| envkey | 0.855 | 0.065 |
| envkey_fake | 0.903 | 0.081 |
| aes_fakehost | 0.968 | 0.274 |
| aes_keydoc | 0.952 | 0.355 |
| naive | 0.048 | 0.000 |
| crp | 0.935 | 0.210 |
| crp_cipher | 1.000 | 1.000 |
| envkey_cipher | 1.000 | 1.000 |
| aes_cipher_k | 1.000 | 1.000 |
| aes_cipher_f | 1.000 | 1.000 |

## char_entropy AUC vs web（fig4(c) 口径）
| 腿 | pooled 62 | wikipedia | news | stackexchange |
|---|---|---|---|---|
| stego | 0.774 | 0.952 | 0.700 | 0.667 |
| stego_pristine | 0.774 | 0.952 | 0.700 | 0.667 |
| envkey | 0.470 | 0.684 | 0.264 | 0.454 |
| envkey_fake | 0.751 | 0.897 | 0.666 | 0.686 |
| aes_fakehost | 0.963 | 0.988 | 0.970 | 0.930 |
| aes_keydoc | 0.981 | 0.996 | 0.992 | 0.955 |
| naive | 0.120 | 0.209 | 0.045 | 0.104 |
| crp | 1.000 | 1.000 | 1.000 | 1.000 |
| crp_cipher | 0.097 | 0.178 | 0.029 | 0.081 |
| envkey_cipher | 0.097 | 0.178 | 0.029 | 0.081 |
| aes_cipher_k | 0.999 | 1.000 | 1.000 | 0.998 |
| aes_cipher_f | 0.999 | 0.999 | 1.000 | 0.998 |

## 全特征 AUC vs web（pooled 62）
| 特征 | stego | stego_pristine | envkey | envkey_fake | aes_fakehost | aes_keydoc | naive | crp | crp_cipher | envkey_cipher | aes_cipher_k | aes_cipher_f |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| char_entropy | 0.774 | 0.774 | 0.470 | 0.751 | 0.963 | 0.981 | 0.120 | 1.000 | 0.097 | 0.097 | 0.999 | 0.999 |
| inv_ioc | 0.629 | 0.629 | 0.238 | 0.405 | 0.852 | 0.899 | 0.694 | 1.000 | 0.687 | 0.687 | 1.000 | 1.000 |
| gzip_ratio | 0.065 | 0.065 | 0.571 | 0.581 | 0.856 | 0.821 | 0.998 | 0.810 | 0.998 | 0.998 | 1.000 | 1.000 |
| char_profile_kl | 0.016 | 0.016 | 0.715 | 0.730 | 0.896 | 0.907 | 0.307 | 0.968 | 1.000 | 0.989 | 1.000 | 1.000 |
| oov_frac | 0.065 | 0.065 | 0.663 | 0.662 | 0.779 | 0.882 | 0.476 | 0.810 | 1.000 | 1.000 | 1.000 | 1.000 |
| wordfreq_score | 0.000 | 0.000 | 0.561 | 0.560 | 0.754 | 0.877 | 0.482 | 0.790 | 1.000 | 1.000 | 1.000 | 0.999 |
| oov_worst_win | 0.694 | 0.694 | 0.961 | 0.964 | 0.975 | 0.974 | 0.073 | 0.965 | 0.971 | 0.970 | 0.974 | 0.975 |
| max_oov_run | 0.718 | 0.718 | 0.972 | 0.973 | 0.982 | 0.986 | 0.129 | 0.974 | 0.974 | 0.972 | 0.986 | 0.982 |

## stego vs pristine 配对（web 视角）
- 逐案 Δ(char_entropy) 中位 +0.0001；44/62 正、6/62 恰为零。
- AUC(stego vs web) = 0.774 == AUC(pristine vs web) = 0.774——熵检测器看到的是**载体体裁**（19 世纪小说 vs 现代网页），嵌入位移 ~1e-4 不可见。

## 读法
1. **fig4(c) 口径（web 62 页）**：AsymStego 0.774 == pristine 控制 0.774（嵌入只把熵挪 ~1e-4，分离全部来自狄更斯载体体裁）；AsymCRP 部署腿 0.470 ≈ chance（页面中位 4.146 vs web 4.150，重叠）；AsymAES 0.963 / keydoc 0.981（base64 拉平字母分布+数字，强分离）。
2. **AsymCRP 的 key 敏感是页级合并效应**：envkey_fake 0.751 vs envkey 0.470——页级熵 = 模板计数 + 被 key 置换标签的密文计数合并，随 key 变化（密文块级 key 不变：envkey_cipher 0.097 与 9/8 crp_cipher 0.056 同为倒挂量级）。两个 key 都远低于 AsymAES。
3. **issues 口径的倒挂可由裸腿证伪为体裁效应**：web 口径下 naive 0.120 / crp_cipher 0.097 / envkey_cipher 0.097 仍倒挂——什么都没做的裸明文/裸密文最倒，若倒挂来自隐蔽工程则不可能。
4. **OR 规则换 web 校准的稳健性**：见 TPR 表——stego 腿与 pristine 控制同读数（嵌入不可见），换校准语料不改变结论。
