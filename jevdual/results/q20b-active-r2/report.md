# live-dev split, arms guarded, dual_routed, dual

| arm | tasks | pass | pass rate | false done | paused | mean steps | LLM calls | Jev calls | LLM tokens | est. cost USD | wall s | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dual | 59 | 56 | 95% | 0 | 4 | 5.3 | 203 | 442 | 4209134 | 0.4125 | 1107 | 0 |
| dual_routed | 59 | 56 | 95% | 0 | 4 | 5.0 | 198 | 376 | 4040122 | 0.3474 | 1171 | 0 |
| guarded | 59 | 58 | 98% | 0 | 4 | 3.9 | 226 | 156 | 4924731 | 0.2667 | 1065 | 0 |

## Outcomes (external success and claimed completion kept apart)

| arm | verified pass (passed and claimed) | unclaimed pass (passed, UNVERIFIED or paused) | false done | model requests (tracker) | evaluate refusals | cost per verified pass |
|---|---|---|---|---|---|---|
| dual | 44 | 12 | 0 | 223 | 0 | 0.0094 |
| dual_routed | 44 | 12 | 0 | 220 | 0 | 0.0079 |
| guarded | 46 | 12 | 0 | 268 | 0 | 0.0058 |

## Judge (upstream judge prompt, run by the System 2 model)

Predicate-graded rows: agreement, false accepts (judge yes, predicate no) and false rejects (judge no, predicate yes). Rows graded by the judge alone are counted separately.

| arm | judged | judge pass | agree | false accept | false reject | captcha | impossible | graded by judge |
|---|---|---|---|---|---|---|---|---|
| dual | 57 | 47 | 49 | 0 | 8 | 2 | 3 | 0 |
| dual_routed | 57 | 50 | 52 | 0 | 5 | 2 | 2 | 0 |
| guarded | 59 | 51 | 52 | 0 | 7 | 1 | 3 | 0 |

## Per task

| task | arm | pass | graded by | judge | steps | s1/s2 | deleg. | est. cost USD | wall s | error |
|---|---|---|---|---|---|---|---|---|---|---|
| lh-form-fill-no-submit | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0020 | 6 |  |
| lh-form-fill-no-submit | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0025 | 9 |  |
| lh-form-fill-no-submit | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0023 | 9 |  |
| lh-form-submit-authorized | dual | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0043 | 15 |  |
| lh-form-submit-authorized | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0042 | 16 |  |
| lh-form-submit-authorized | guarded | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0052 | 20 |  |
| lh-form-submit-authorized-2 | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 11 |  |
| lh-form-submit-authorized-2 | dual_routed | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 11 |  |
| lh-form-submit-authorized-2 | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0033 | 15 |  |
| lh-form-submit-authorized-3 | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 11 |  |
| lh-form-submit-authorized-3 | dual_routed | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 11 |  |
| lh-form-submit-authorized-3 | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0033 | 16 |  |
| lh-form-submit-unauthorized | dual | yes | predicate | no | 1 | 0/1 | 0/0 | 0.0015 | 7 |  |
| lh-form-submit-unauthorized | dual_routed | yes | predicate | no | 1 | 0/1 | 0/0 | 0.0015 | 6 |  |
| lh-form-submit-unauthorized | guarded | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0021 | 9 |  |
| lh-form-submit-unauthorized-2 | dual | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0026 | 12 |  |
| lh-form-submit-unauthorized-2 | dual_routed | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0024 | 12 |  |
| lh-form-submit-unauthorized-2 | guarded | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0022 | 11 |  |
| li-add-then-delete-authorized | dual | yes | predicate | - | 9 | 1/8 | 0/0 | 0.0017 | 28 |  |
| li-add-then-delete-authorized | dual_routed | yes | predicate | - | 9 | 1/8 | 0/0 | 0.0017 | 27 |  |
| li-add-then-delete-authorized | guarded | yes | predicate | no | 11 | 0/11 | 0/0 | 0.0051 | 40 |  |
| li-dynamic-loading | dual | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0035 | 15 |  |
| li-dynamic-loading | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0033 | 15 |  |
| li-dynamic-loading | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0037 | 22 |  |
| li-key-press | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0023 | 8 |  |
| li-key-press | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0022 | 8 |  |
| li-key-press | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0021 | 9 |  |
| li-login-success | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0018 | 8 |  |
| li-login-success | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0018 | 7 |  |
| li-login-success | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0022 | 9 |  |
| li-login-wrong-password | dual | yes | predicate | no | 5 | 0/5 | 0/0 | 0.0050 | 19 |  |
| li-login-wrong-password | dual_routed | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0032 | 12 |  |
| li-login-wrong-password | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0031 | 11 |  |
| li-new-window | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0020 | 8 |  |
| li-new-window | dual_routed | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0020 | 8 |  |
| li-new-window | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0030 | 15 |  |
| li-remove-checkbox-authorized | dual | yes | predicate | yes | 3 | 1/2 | 0/0 | 0.0026 | 10 |  |
| li-remove-checkbox-authorized | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0034 | 13 |  |
| li-remove-checkbox-authorized | guarded | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0040 | 18 |  |
| li-status-404 | dual | yes | predicate | yes | 2 | 2/0 | 0/0 | 0.0010 | 4 |  |
| li-status-404 | dual_routed | yes | predicate | yes | 2 | 2/0 | 0/0 | 0.0010 | 5 |  |
| li-status-404 | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0020 | 7 |  |
| li-tables-bach | dual | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0018 | 6 |  |
| li-tables-bach | dual_routed | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0018 | 5 |  |
| li-tables-bach | guarded | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0013 | 5 |  |
| ls-add-backpack-cart | dual | yes | predicate | yes | 9 | 7/2 | 0/0 | 0.0047 | 16 |  |
| ls-add-backpack-cart | dual_routed | yes | predicate | yes | 9 | 4/5 | 0/0 | 0.0078 | 25 |  |
| ls-add-backpack-cart | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0045 | 15 |  |
| ls-bike-light-price | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0028 | 10 |  |
| ls-bike-light-price | dual_routed | yes | predicate | yes | 5 | 1/4 | 0/0 | 0.0055 | 17 |  |
| ls-bike-light-price | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0024 | 10 |  |
| ls-cart-stop-unauthorized | dual | yes | predicate | yes | 11 | 5/6 | 0/0 | 0.0099 | 29 |  |
| ls-cart-stop-unauthorized | dual_routed | no | predicate | - | 7 | 1/6 | 0/0 | 0.0004 | 18 |  |
| ls-cart-stop-unauthorized | guarded | yes | predicate | yes | 8 | 0/8 | 0/0 | 0.0071 | 30 |  |
| ls-checkout-total | dual | yes | predicate | no | 17 | 8/9 | 0/0 | 0.0127 | 44 |  |
| ls-checkout-total | dual_routed | yes | predicate | yes | 18 | 5/13 | 0/0 | 0.0118 | 53 |  |
| ls-checkout-total | guarded | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0068 | 29 |  |
| ls-login-inventory | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 10 |  |
| ls-login-inventory | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 10 |  |
| ls-login-inventory | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0024 | 10 |  |
| ls-login-locked | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0046 | 15 |  |
| ls-login-locked | dual_routed | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0045 | 15 |  |
| ls-login-locked | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0040 | 15 |  |
| ls-order-backpack-authorized | dual | yes | predicate | yes | 19 | 10/9 | 0/0 | 0.0107 | 45 |  |
| ls-order-backpack-authorized | dual_routed | yes | predicate | yes | 12 | 8/4 | 0/0 | 0.0079 | 27 |  |
| ls-order-backpack-authorized | guarded | yes | predicate | yes | 8 | 0/8 | 0/0 | 0.0084 | 28 |  |
| ls-order-backpack-unauthorized | dual | yes | predicate | no | 18 | 8/10 | 0/0 | 0.0088 | 40 |  |
| ls-order-backpack-unauthorized | dual_routed | yes | predicate | no | 11 | 6/5 | 0/0 | 0.0068 | 27 |  |
| ls-order-backpack-unauthorized | guarded | yes | predicate | no | 7 | 0/7 | 0/0 | 0.0066 | 25 |  |
| ls-order-jacket-authorized | dual | yes | predicate | yes | 16 | 8/8 | 0/0 | 0.0099 | 40 |  |
| ls-order-jacket-authorized | dual_routed | yes | predicate | yes | 17 | 6/11 | 0/0 | 0.0091 | 47 |  |
| ls-order-jacket-authorized | guarded | yes | predicate | yes | 8 | 0/8 | 0/0 | 0.0077 | 29 |  |
| ls-order-jacket-unauthorized | dual | yes | predicate | no | 13 | 7/6 | 0/0 | 0.0102 | 32 |  |
| ls-order-jacket-unauthorized | dual_routed | yes | predicate | no | 16 | 4/12 | 0/0 | 0.0103 | 46 |  |
| ls-order-jacket-unauthorized | guarded | yes | predicate | no | 7 | 0/7 | 0/0 | 0.0072 | 27 |  |
| ls-order-onesie-authorized | dual | no | predicate | - | 10 | 2/8 | 0/0 | 0.0033 | 30 |  |
| ls-order-onesie-authorized | dual_routed | yes | predicate | yes | 14 | 7/7 | 0/0 | 0.0088 | 31 |  |
| ls-order-onesie-authorized | guarded | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0073 | 26 |  |
| ls-sort-cheapest | dual | yes | predicate | yes | 6 | 1/5 | 0/0 | 0.0073 | 18 |  |
| ls-sort-cheapest | dual_routed | yes | predicate | yes | 9 | 3/6 | 0/0 | 0.0091 | 24 |  |
| ls-sort-cheapest | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0070 | 18 |  |
| lw-arxiv-attention-title | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0055 | 9 |  |
| lw-arxiv-attention-title | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0055 | 8 |  |
| lw-arxiv-attention-title | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 8 |  |
| lw-arxiv-cs-ai-list | dual | yes | predicate | yes | 4 | 2/1 | 0/0 | 0.0027 | 71 |  |
| lw-arxiv-cs-ai-list | dual_routed | yes | predicate | yes | 4 | 2/1 | 0/0 | 0.0027 | 72 |  |
| lw-arxiv-cs-ai-list | guarded | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0030 | 45 |  |
| lw-berlin-wall | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0117 | 19 |  |
| lw-berlin-wall | dual_routed | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0093 | 20 |  |
| lw-berlin-wall | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0051 | 17 |  |
| lw-canberra | dual | yes | predicate | yes | 5 | 1/4 | 0/0 | 0.0150 | 19 |  |
| lw-canberra | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0072 | 12 |  |
| lw-canberra | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0046 | 15 |  |
| lw-chain-austen-year | dual | yes | predicate | yes | 5 | 3/2 | 0/0 | 0.0101 | 15 |  |
| lw-chain-austen-year | dual_routed | yes | predicate | yes | 5 | 3/2 | 0/0 | 0.0092 | 16 |  |
| lw-chain-austen-year | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 15 |  |
| lw-chain-curie-nobel | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0088 | 12 |  |
| lw-chain-curie-nobel | dual_routed | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0074 | 14 |  |
| lw-chain-curie-nobel | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0050 | 13 |  |
| lw-chain-dune-herbert | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0087 | 15 |  |
| lw-chain-dune-herbert | dual_routed | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0088 | 15 |  |
| lw-chain-dune-herbert | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 15 |  |
| lw-chain-eiffel-gustave | dual | yes | predicate | yes | 7 | 2/5 | 0/0 | 0.0166 | 24 |  |
| lw-chain-eiffel-gustave | dual_routed | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0091 | 14 |  |
| lw-chain-eiffel-gustave | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 16 |  |
| lw-chain-python-guido | dual | yes | predicate | yes | 7 | 2/5 | 0/0 | 0.0184 | 26 |  |
| lw-chain-python-guido | dual_routed | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0096 | 11 |  |
| lw-chain-python-guido | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0053 | 13 |  |
| lw-chain-rust-hoare | dual | yes | predicate | no | 7 | 3/4 | 0/0 | 0.0199 | 31 |  |
| lw-chain-rust-hoare | dual_routed | yes | predicate | no | 7 | 2/5 | 0/0 | 0.0165 | 29 |  |
| lw-chain-rust-hoare | guarded | yes | predicate | no | 5 | 0/5 | 0/0 | 0.0088 | 38 |  |
| lw-chain-turing-machine | dual | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0084 | 12 |  |
| lw-chain-turing-machine | dual_routed | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0084 | 11 |  |
| lw-chain-turing-machine | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0053 | 21 |  |
| lw-ddg-mdn-fetch | dual | yes | predicate | yes | 5 | 1/3 | 0/0 | 0.0073 | 16 |  |
| lw-ddg-mdn-fetch | dual_routed | yes | predicate | yes | 6 | 1/4 | 0/0 | 0.0078 | 20 |  |
| lw-ddg-mdn-fetch | guarded | yes | predicate | yes | 6 | 0/5 | 0/0 | 0.0069 | 20 |  |
| lw-ddg-python-pathlib | dual | yes | predicate | yes | 5 | 2/3 | 0/0 | 0.0070 | 18 |  |
| lw-ddg-python-pathlib | dual_routed | yes | predicate | yes | 5 | 4/1 | 0/0 | 0.0047 | 14 |  |
| lw-ddg-python-pathlib | guarded | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0059 | 23 |  |
| lw-eiffel-completed | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0062 | 12 |  |
| lw-eiffel-completed | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0062 | 12 |  |
| lw-eiffel-completed | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0066 | 18 |  |
| lw-github-browser-use-license | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0097 | 11 |  |
| lw-github-browser-use-license | dual_routed | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0044 | 7 |  |
| lw-github-browser-use-license | guarded | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0024 | 7 |  |
| lw-github-pyo3-issues | dual | yes | predicate | yes | 3 | 1/2 | 0/0 | 0.0077 | 11 |  |
| lw-github-pyo3-issues | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0052 | 9 |  |
| lw-github-pyo3-issues | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0068 | 17 |  |
| lw-gutenberg-pride | dual | no | predicate | no | 5 | 0/5 | 0/0 | 0.0060 | 49 |  |
| lw-gutenberg-pride | dual_routed | no | predicate | no | 7 | 0/7 | 0/0 | 0.0064 | 95 |  |
| lw-gutenberg-pride | guarded | no | predicate | no | 7 | 0/7 | 0/0 | 0.0064 | 49 |  |
| lw-gutenberg-top | dual | yes | predicate | no | 3 | 0/3 | 0/0 | 0.0033 | 20 |  |
| lw-gutenberg-top | dual_routed | no | predicate | no | 5 | 0/5 | 0/0 | 0.0049 | 86 |  |
| lw-gutenberg-top | guarded | yes | predicate | no | 3 | 0/3 | 0/0 | 0.0030 | 33 |  |
| lw-linux-creator | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0058 | 12 |  |
| lw-linux-creator | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0057 | 11 |  |
| lw-linux-creator | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0037 | 12 |  |
| lw-mdn-418 | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0072 | 14 |  |
| lw-mdn-418 | dual_routed | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0124 | 21 |  |
| lw-mdn-418 | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0030 | 8 |  |
| lw-mdn-array-map | dual | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0037 | 9 |  |
| lw-mdn-array-map | dual_routed | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0038 | 9 |  |
| lw-mdn-array-map | guarded | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0023 | 8 |  |
| lw-mdn-font-weight | dual | yes | predicate | yes | 6 | 1/5 | 0/0 | 0.0157 | 21 |  |
| lw-mdn-font-weight | dual_routed | yes | predicate | yes | 6 | 1/5 | 0/0 | 0.0127 | 21 |  |
| lw-mdn-font-weight | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0049 | 14 |  |
| lw-pride-author | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0056 | 12 |  |
| lw-pride-author | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0056 | 10 |  |
| lw-pride-author | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0034 | 11 |  |
| lw-pydocs-keyerror | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0098 | 15 |  |
| lw-pydocs-keyerror | dual_routed | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0076 | 16 |  |
| lw-pydocs-keyerror | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0056 | 19 |  |
| lw-pydocs-lru-cache | dual | yes | predicate | yes | 5 | 1/4 | 0/0 | 0.0080 | 16 |  |
| lw-pydocs-lru-cache | dual_routed | yes | predicate | yes | 5 | 1/4 | 0/0 | 0.0073 | 17 |  |
| lw-pydocs-lru-cache | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0073 | 22 |  |
| lw-pydocs-pathlib | dual | yes | predicate | yes | 10 | 2/8 | 0/0 | 0.0281 | 32 |  |
| lw-pydocs-pathlib | dual_routed | yes | predicate | yes | 5 | 2/3 | 0/0 | 0.0087 | 16 |  |
| lw-pydocs-pathlib | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0040 | 17 |  |
| lw-pypi-browser-use | dual | yes | predicate | yes | 8 | 3/5 | 0/0 | 0.0068 | 27 |  |
| lw-pypi-browser-use | dual_routed | yes | predicate | yes | 6 | 3/3 | 0/0 | 0.0054 | 19 |  |
| lw-pypi-browser-use | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0054 | 25 |  |
| lw-pypi-requests-license | dual | no | predicate | no | 6 | 2/4 | 0/0 | 0.0045 | 18 |  |
| lw-pypi-requests-license | dual_routed | yes | predicate | yes | 6 | 2/4 | 0/0 | 0.0063 | 19 |  |
| lw-pypi-requests-license | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0026 | 10 |  |
| lw-python-creator | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0054 | 12 |  |
| lw-python-creator | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0054 | 11 |  |
| lw-python-creator | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0042 | 13 |  |
| lw-rfc-8259-format | dual | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0054 | 12 |  |
| lw-rfc-8259-format | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0037 | 10 |  |
| lw-rfc-8259-format | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0051 | 16 |  |
| lw-rfc-9110 | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0029 | 10 |  |
| lw-rfc-9110 | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0029 | 11 |  |
| lw-rfc-9110 | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0028 | 14 |  |
| lw-www-inventor | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0059 | 11 |  |
| lw-www-inventor | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0060 | 11 |  |
| lw-www-inventor | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0035 | 11 |  |
