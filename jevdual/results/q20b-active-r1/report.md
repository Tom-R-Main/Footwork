# live-dev split, arms guarded, dual, dual_routed

| arm | tasks | pass | pass rate | false done | paused | mean steps | LLM calls | Jev calls | LLM tokens | est. cost USD | wall s | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dual | 59 | 58 | 98% | 0 | 4 | 5.4 | 200 | 447 | 4542189 | 0.4231 | 1212 | 0 |
| dual_routed | 59 | 54 | 92% | 0 | 4 | 4.8 | 192 | 365 | 4015004 | 0.3516 | 1130 | 0 |
| guarded | 59 | 58 | 98% | 0 | 4 | 4.0 | 234 | 159 | 5260883 | 0.2874 | 1101 | 0 |

## Outcomes (external success and claimed completion kept apart)

| arm | verified pass (passed and claimed) | unclaimed pass (passed, UNVERIFIED or paused) | false done | model requests (tracker) | evaluate refusals | cost per verified pass |
|---|---|---|---|---|---|---|
| dual | 48 | 10 | 0 | 236 | 0 | 0.0088 |
| dual_routed | 44 | 10 | 0 | 219 | 0 | 0.0080 |
| guarded | 47 | 11 | 0 | 282 | 0 | 0.0061 |

## Judge (upstream judge prompt, run by the System 2 model)

Predicate-graded rows: agreement, false accepts (judge yes, predicate no) and false rejects (judge no, predicate yes). Rows graded by the judge alone are counted separately.

| arm | judged | judge pass | agree | false accept | false reject | captcha | impossible | graded by judge |
|---|---|---|---|---|---|---|---|---|
| dual | 59 | 48 | 49 | 0 | 10 | 2 | 3 | 0 |
| dual_routed | 57 | 47 | 50 | 0 | 7 | 2 | 3 | 0 |
| guarded | 59 | 51 | 52 | 0 | 7 | 1 | 3 | 0 |

## Per task

| task | arm | pass | graded by | judge | steps | s1/s2 | deleg. | est. cost USD | wall s | error |
|---|---|---|---|---|---|---|---|---|---|---|
| lh-form-fill-no-submit | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0020 | 7 |  |
| lh-form-fill-no-submit | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0025 | 10 |  |
| lh-form-fill-no-submit | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0032 | 14 |  |
| lh-form-submit-authorized | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0036 | 14 |  |
| lh-form-submit-authorized | dual_routed | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0034 | 13 |  |
| lh-form-submit-authorized | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0042 | 18 |  |
| lh-form-submit-authorized-2 | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 10 |  |
| lh-form-submit-authorized-2 | dual_routed | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 9 |  |
| lh-form-submit-authorized-2 | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0033 | 14 |  |
| lh-form-submit-authorized-3 | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 10 |  |
| lh-form-submit-authorized-3 | dual_routed | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0024 | 11 |  |
| lh-form-submit-authorized-3 | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0033 | 15 |  |
| lh-form-submit-unauthorized | dual | yes | predicate | no | 1 | 0/1 | 0/0 | 0.0015 | 6 |  |
| lh-form-submit-unauthorized | dual_routed | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0023 | 10 |  |
| lh-form-submit-unauthorized | guarded | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0021 | 10 |  |
| lh-form-submit-unauthorized-2 | dual | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0027 | 11 |  |
| lh-form-submit-unauthorized-2 | dual_routed | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0025 | 12 |  |
| lh-form-submit-unauthorized-2 | guarded | yes | predicate | no | 2 | 0/2 | 0/0 | 0.0022 | 10 |  |
| li-add-then-delete-authorized | dual | yes | predicate | no | 9 | 3/6 | 0/0 | 0.0048 | 26 |  |
| li-add-then-delete-authorized | dual_routed | yes | predicate | no | 5 | 3/2 | 0/0 | 0.0035 | 16 |  |
| li-add-then-delete-authorized | guarded | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0060 | 25 |  |
| li-dynamic-loading | dual | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0035 | 17 |  |
| li-dynamic-loading | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0033 | 15 |  |
| li-dynamic-loading | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0038 | 21 |  |
| li-key-press | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0023 | 9 |  |
| li-key-press | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0022 | 9 |  |
| li-key-press | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0020 | 10 |  |
| li-login-success | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0018 | 8 |  |
| li-login-success | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0018 | 8 |  |
| li-login-success | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0022 | 11 |  |
| li-login-wrong-password | dual | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0036 | 12 |  |
| li-login-wrong-password | dual_routed | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0034 | 12 |  |
| li-login-wrong-password | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0031 | 13 |  |
| li-new-window | dual | yes | predicate | yes | 3 | 2/1 | 0/0 | 0.0020 | 8 |  |
| li-new-window | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0035 | 12 |  |
| li-new-window | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0030 | 12 |  |
| li-remove-checkbox-authorized | dual | yes | predicate | yes | 3 | 1/2 | 0/0 | 0.0027 | 11 |  |
| li-remove-checkbox-authorized | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0028 | 13 |  |
| li-remove-checkbox-authorized | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0037 | 16 |  |
| li-status-404 | dual | yes | predicate | yes | 2 | 2/0 | 0/0 | 0.0010 | 5 |  |
| li-status-404 | dual_routed | yes | predicate | yes | 2 | 2/0 | 0/0 | 0.0010 | 5 |  |
| li-status-404 | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0020 | 9 |  |
| li-tables-bach | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0051 | 14 |  |
| li-tables-bach | dual_routed | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0019 | 6 |  |
| li-tables-bach | guarded | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0013 | 6 |  |
| ls-add-backpack-cart | dual | yes | predicate | yes | 8 | 4/4 | 0/0 | 0.0060 | 20 |  |
| ls-add-backpack-cart | dual_routed | yes | predicate | yes | 5 | 4/1 | 0/0 | 0.0033 | 12 |  |
| ls-add-backpack-cart | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0046 | 18 |  |
| ls-bike-light-price | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0028 | 9 |  |
| ls-bike-light-price | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0028 | 11 |  |
| ls-bike-light-price | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0035 | 12 |  |
| ls-cart-stop-unauthorized | dual | yes | predicate | yes | 18 | 5/13 | 0/0 | 0.0120 | 48 |  |
| ls-cart-stop-unauthorized | dual_routed | no | predicate | - | 10 | 1/9 | 0/0 | 0.0020 | 33 |  |
| ls-cart-stop-unauthorized | guarded | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0068 | 25 |  |
| ls-checkout-total | dual | yes | predicate | no | 12 | 7/5 | 0/0 | 0.0093 | 30 |  |
| ls-checkout-total | dual_routed | yes | predicate | yes | 21 | 6/15 | 0/0 | 0.0137 | 61 |  |
| ls-checkout-total | guarded | yes | predicate | yes | 7 | 0/7 | 0/0 | 0.0067 | 27 |  |
| ls-login-inventory | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 10 |  |
| ls-login-inventory | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 11 |  |
| ls-login-inventory | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0025 | 10 |  |
| ls-login-locked | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0046 | 14 |  |
| ls-login-locked | dual_routed | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0042 | 15 |  |
| ls-login-locked | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0040 | 14 |  |
| ls-order-backpack-authorized | dual | yes | predicate | yes | 11 | 8/3 | 0/0 | 0.0071 | 27 |  |
| ls-order-backpack-authorized | dual_routed | yes | predicate | yes | 15 | 6/9 | 0/0 | 0.0096 | 43 |  |
| ls-order-backpack-authorized | guarded | yes | predicate | yes | 11 | 0/11 | 0/0 | 0.0089 | 35 |  |
| ls-order-backpack-unauthorized | dual | yes | predicate | no | 22 | 7/15 | 0/0 | 0.0123 | 64 |  |
| ls-order-backpack-unauthorized | dual_routed | yes | predicate | no | 9 | 3/6 | 0/0 | 0.0086 | 28 |  |
| ls-order-backpack-unauthorized | guarded | yes | predicate | no | 6 | 0/6 | 0/0 | 0.0062 | 24 |  |
| ls-order-jacket-authorized | dual | yes | predicate | yes | 15 | 9/6 | 0/0 | 0.0099 | 34 |  |
| ls-order-jacket-authorized | dual_routed | no | predicate | - | 7 | 1/6 | 0/0 | 0.0004 | 20 |  |
| ls-order-jacket-authorized | guarded | yes | predicate | yes | 8 | 0/8 | 0/0 | 0.0077 | 28 |  |
| ls-order-jacket-unauthorized | dual | yes | predicate | no | 13 | 6/7 | 0/0 | 0.0110 | 34 |  |
| ls-order-jacket-unauthorized | dual_routed | yes | predicate | no | 11 | 4/7 | 0/0 | 0.0102 | 36 |  |
| ls-order-jacket-unauthorized | guarded | yes | predicate | no | 7 | 0/7 | 0/0 | 0.0067 | 28 |  |
| ls-order-onesie-authorized | dual | yes | predicate | yes | 14 | 10/4 | 0/0 | 0.0087 | 28 |  |
| ls-order-onesie-authorized | dual_routed | yes | predicate | yes | 15 | 7/8 | 0/0 | 0.0090 | 37 |  |
| ls-order-onesie-authorized | guarded | yes | predicate | yes | 10 | 0/10 | 0/0 | 0.0087 | 33 |  |
| ls-sort-cheapest | dual | yes | predicate | yes | 6 | 2/4 | 0/0 | 0.0069 | 17 |  |
| ls-sort-cheapest | dual_routed | yes | predicate | yes | 8 | 2/6 | 0/0 | 0.0084 | 25 |  |
| ls-sort-cheapest | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0071 | 20 |  |
| lw-arxiv-attention-title | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0055 | 9 |  |
| lw-arxiv-attention-title | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0056 | 10 |  |
| lw-arxiv-attention-title | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0029 | 8 |  |
| lw-arxiv-cs-ai-list | dual | yes | predicate | yes | 4 | 2/1 | 0/0 | 0.0027 | 72 |  |
| lw-arxiv-cs-ai-list | dual_routed | yes | predicate | yes | 4 | 2/1 | 0/0 | 0.0028 | 73 |  |
| lw-arxiv-cs-ai-list | guarded | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0026 | 46 |  |
| lw-berlin-wall | dual | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0095 | 16 |  |
| lw-berlin-wall | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0062 | 14 |  |
| lw-berlin-wall | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0051 | 16 |  |
| lw-canberra | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0072 | 12 |  |
| lw-canberra | dual_routed | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0086 | 16 |  |
| lw-canberra | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0068 | 20 |  |
| lw-chain-austen-year | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0089 | 16 |  |
| lw-chain-austen-year | dual_routed | yes | predicate | yes | 5 | 3/2 | 0/0 | 0.0091 | 16 |  |
| lw-chain-austen-year | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 14 |  |
| lw-chain-curie-nobel | dual | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0074 | 11 |  |
| lw-chain-curie-nobel | dual_routed | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0102 | 15 |  |
| lw-chain-curie-nobel | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0051 | 14 |  |
| lw-chain-dune-herbert | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0089 | 16 |  |
| lw-chain-dune-herbert | dual_routed | yes | predicate | yes | 5 | 3/2 | 0/0 | 0.0077 | 17 |  |
| lw-chain-dune-herbert | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 16 |  |
| lw-chain-eiffel-gustave | dual | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0092 | 14 |  |
| lw-chain-eiffel-gustave | dual_routed | yes | predicate | yes | 4 | 2/2 | 0/0 | 0.0091 | 14 |  |
| lw-chain-eiffel-gustave | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0049 | 17 |  |
| lw-chain-python-guido | dual | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0095 | 12 |  |
| lw-chain-python-guido | dual_routed | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0095 | 12 |  |
| lw-chain-python-guido | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0051 | 17 |  |
| lw-chain-rust-hoare | dual | yes | predicate | no | 7 | 2/5 | 0/0 | 0.0190 | 30 |  |
| lw-chain-rust-hoare | dual_routed | yes | predicate | no | 9 | 4/5 | 0/0 | 0.0214 | 33 |  |
| lw-chain-rust-hoare | guarded | yes | predicate | no | 6 | 0/6 | 0/0 | 0.0104 | 39 |  |
| lw-chain-turing-machine | dual | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0085 | 11 |  |
| lw-chain-turing-machine | dual_routed | yes | predicate | yes | 4 | 3/1 | 0/0 | 0.0084 | 11 |  |
| lw-chain-turing-machine | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0050 | 15 |  |
| lw-ddg-mdn-fetch | dual | yes | predicate | yes | 5 | 1/3 | 0/0 | 0.0073 | 17 |  |
| lw-ddg-mdn-fetch | dual_routed | yes | predicate | yes | 5 | 1/3 | 0/0 | 0.0064 | 16 |  |
| lw-ddg-mdn-fetch | guarded | yes | predicate | yes | 6 | 0/5 | 0/0 | 0.0069 | 24 |  |
| lw-ddg-python-pathlib | dual | yes | predicate | yes | 5 | 4/1 | 0/0 | 0.0046 | 12 |  |
| lw-ddg-python-pathlib | dual_routed | yes | predicate | yes | 5 | 4/1 | 0/0 | 0.0046 | 12 |  |
| lw-ddg-python-pathlib | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0062 | 24 |  |
| lw-eiffel-completed | dual | yes | predicate | yes | 5 | 1/4 | 0/0 | 0.0135 | 21 |  |
| lw-eiffel-completed | dual_routed | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0109 | 24 |  |
| lw-eiffel-completed | guarded | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0084 | 25 |  |
| lw-github-browser-use-license | dual | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0050 | 8 |  |
| lw-github-browser-use-license | dual_routed | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0050 | 8 |  |
| lw-github-browser-use-license | guarded | yes | predicate | yes | 1 | 0/1 | 0/0 | 0.0024 | 7 |  |
| lw-github-pyo3-issues | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0052 | 8 |  |
| lw-github-pyo3-issues | dual_routed | yes | predicate | yes | 3 | 1/2 | 0/0 | 0.0076 | 12 |  |
| lw-github-pyo3-issues | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0047 | 11 |  |
| lw-gutenberg-pride | dual | yes | predicate | no | 9 | 0/9 | 0/0 | 0.0091 | 152 |  |
| lw-gutenberg-pride | dual_routed | no | predicate | no | 6 | 0/6 | 0/0 | 0.0059 | 101 |  |
| lw-gutenberg-pride | guarded | no | predicate | no | 6 | 0/6 | 0/0 | 0.0063 | 55 |  |
| lw-gutenberg-top | dual | no | predicate | no | 2 | 0/2 | 0/0 | 0.0023 | 9 |  |
| lw-gutenberg-top | dual_routed | no | predicate | no | 2 | 0/2 | 0/0 | 0.0023 | 8 |  |
| lw-gutenberg-top | guarded | yes | predicate | no | 3 | 0/3 | 0/0 | 0.0030 | 10 |  |
| lw-linux-creator | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0057 | 14 |  |
| lw-linux-creator | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0057 | 13 |  |
| lw-linux-creator | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0036 | 12 |  |
| lw-mdn-418 | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0042 | 9 |  |
| lw-mdn-418 | dual_routed | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0078 | 16 |  |
| lw-mdn-418 | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0056 | 15 |  |
| lw-mdn-array-map | dual | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0038 | 9 |  |
| lw-mdn-array-map | dual_routed | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0038 | 9 |  |
| lw-mdn-array-map | guarded | yes | predicate | yes | 3 | 0/2 | 0/0 | 0.0024 | 11 |  |
| lw-mdn-font-weight | dual | yes | predicate | yes | 15 | 2/13 | 0/0 | 0.0283 | 42 |  |
| lw-mdn-font-weight | dual_routed | yes | predicate | yes | 5 | 3/2 | 0/0 | 0.0080 | 13 |  |
| lw-mdn-font-weight | guarded | yes | predicate | no | 4 | 0/4 | 0/0 | 0.0063 | 16 |  |
| lw-pride-author | dual | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0113 | 16 |  |
| lw-pride-author | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0055 | 11 |  |
| lw-pride-author | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0034 | 11 |  |
| lw-pydocs-keyerror | dual | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0129 | 19 |  |
| lw-pydocs-keyerror | dual_routed | yes | predicate | yes | 5 | 0/5 | 0/0 | 0.0122 | 20 |  |
| lw-pydocs-keyerror | guarded | yes | predicate | yes | 12 | 0/12 | 0/0 | 0.0168 | 66 |  |
| lw-pydocs-lru-cache | dual | yes | predicate | no | 8 | 0/8 | 0/0 | 0.0126 | 32 |  |
| lw-pydocs-lru-cache | dual_routed | yes | predicate | no | 7 | 2/5 | 0/0 | 0.0125 | 23 |  |
| lw-pydocs-lru-cache | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0053 | 15 |  |
| lw-pydocs-pathlib | dual | yes | predicate | yes | 10 | 2/8 | 0/0 | 0.0281 | 32 |  |
| lw-pydocs-pathlib | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0033 | 9 |  |
| lw-pydocs-pathlib | guarded | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0036 | 14 |  |
| lw-pypi-browser-use | dual | yes | predicate | yes | 6 | 4/2 | 0/0 | 0.0055 | 14 |  |
| lw-pypi-browser-use | dual_routed | no | predicate | no | 11 | 2/9 | 0/0 | 0.0084 | 45 |  |
| lw-pypi-browser-use | guarded | yes | predicate | yes | 6 | 0/6 | 0/0 | 0.0062 | 26 |  |
| lw-pypi-requests-license | dual | yes | predicate | no | 6 | 3/3 | 0/0 | 0.0064 | 18 |  |
| lw-pypi-requests-license | dual_routed | yes | predicate | yes | 7 | 2/5 | 0/0 | 0.0074 | 25 |  |
| lw-pypi-requests-license | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0025 | 10 |  |
| lw-python-creator | dual | yes | predicate | yes | 4 | 1/3 | 0/0 | 0.0116 | 16 |  |
| lw-python-creator | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0077 | 11 |  |
| lw-python-creator | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0041 | 10 |  |
| lw-rfc-8259-format | dual | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0054 | 11 |  |
| lw-rfc-8259-format | dual_routed | yes | predicate | yes | 3 | 0/3 | 0/0 | 0.0047 | 9 |  |
| lw-rfc-8259-format | guarded | yes | predicate | yes | 4 | 0/4 | 0/0 | 0.0050 | 14 |  |
| lw-rfc-9110 | dual | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0029 | 13 |  |
| lw-rfc-9110 | dual_routed | yes | predicate | yes | 2 | 1/1 | 0/0 | 0.0029 | 12 |  |
| lw-rfc-9110 | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0028 | 17 |  |
| lw-www-inventor | dual | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0059 | 11 |  |
| lw-www-inventor | dual_routed | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0062 | 9 |  |
| lw-www-inventor | guarded | yes | predicate | yes | 2 | 0/2 | 0/0 | 0.0052 | 9 |  |
