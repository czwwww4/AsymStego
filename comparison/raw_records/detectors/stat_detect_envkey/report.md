# AsymCRP（envkey）腿统计检测器过检

- 检测器/校准与 9/8 v2、9/20 AES 完全同款（stat_detect_audit.py）：benign GitHub issues 校准，OR(char_profile_kl/oov_frac/wordfreq_score/oov_worst_win/max_oov_run)，τ=5% FPR 分位。
- 三腿 62/腿：envkey / envkey_fake（cover 整页，deploy 产物与 audit cover 双重校验过的恢复版）+ 裸密文对照（payload Ciphertext 行）。
- 参考（同校准）：OR-TPR naive 0.0% / crp 77.4% / crp_cipher 100% / stego 0% / aes_keydoc 90.3% / aes_fakehost 75.8%；char_entropy AUC crp 0.984（key 串撑起）/ crp_cipher 0.056 / stego 0.339 / aes_fakehost 0.834。

## 部署式 OR 规则 TPR
| 腿 | τ@5% | τ@0% |
|---|---|---|
| envkey | 0.726 | 0.210 |
| envkey_fake | 0.710 | 0.306 |
| envkey_cipher | 1.000 | 1.000 |

## 各腿特征中位数
| 特征 | envkey | envkey_fake | envkey_cipher |
|---|---|---|---|
| char_entropy | 4.146 | 4.185 | 3.985 |
| inv_ioc | -0.06838 | -0.06715 | -0.06238 |
| gzip_ratio | 0.5009 | 0.5033 | 0.9679 |
| char_profile_kl | 0.06685 | 0.07005 | 0.5592 |
| oov_frac | 0.0975 | 0.0975 | 0.9524 |
| wordfreq_score | 4.012 | 4.014 | 7.906 |
| oov_worst_win | 1 | 1 | 1 |
| max_oov_run | 15 | 15 | 15 |

## AUC vs benign-issues
| 特征 | envkey | envkey_fake | envkey_cipher |
|---|---|---|---|
| char_entropy | 0.168 | 0.404 | 0.056 |
| inv_ioc | 0.128 | 0.196 | 0.541 |
| gzip_ratio | 0.661 | 0.663 | 1.000 |
| char_profile_kl | 0.484 | 0.512 | 0.961 |
| oov_frac | 0.198 | 0.198 | 1.000 |
| wordfreq_score | 0.226 | 0.225 | 1.000 |
| oov_worst_win | 0.882 | 0.891 | 0.907 |
| max_oov_run | 0.927 | 0.936 | 0.927 |

## 读法
1. **熵检测器对 AsymCRP 页失明**（预期落位）：envkey 页 = 模板 + 密文，无 key 串；单表替换保字母多重集 → 密文 char_entropy == 明文，页面统计 ≈ 自然英文 → AUC 不高于 naive 腿量级。CRP 基线 0.984 的分离全部来自印在页上的 26 全异字母 key 串——AsymCRP 把 key 挪进环境即抹掉该信号。
2. **块级不变式成立、页级不成立**：envkey vs fakehost 密文熵逐案相等（62/62），且 envkey_cipher AUC 0.056 与 9/8 crp_cipher 0.056 精确一致——单表替换只重贴字母标签、字母计数向量不变，密文熵与 key 无关（跨腿跨 key 确定性复现）。整页熵逐案不等（0/62）：模板逐字母计数与被 key 置换标签的密文计数合并随 key 变化，两腿页面 AUC 0.168 vs 0.404 的差是 key 标签分配噪声；两者都在 chance 之下，「熵检测器对 AsymCRP 页失明」的结论不受影响。
