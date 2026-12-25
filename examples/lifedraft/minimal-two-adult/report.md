# Strategy Optimizer Results

## Situation Summary

| Metric | Value |
| --- | --- |
| Primary Income | $118,000/yr |
| Spouse Income | $96,000/yr |
| House Value | $650,000 |
| Current Mortgage | $340,000 |
| Current Loan-to-Value | 52.3% |
| Margin Available | $150,000 |
| Refinance Cash-Out (80%) | $180,000 |
| Registered Room | $117,000 |
| Min Loan-to-Value to Fill | 52.3% |
| RESP Balance | $46,000 |

## Model Fidelity

As of 2026 | CAD | nominal dollars
Known approximations affecting this run's headline figures:
- net_benefit prices the RRSP / RRIF / spousal RRSP / LIF / LIRA balances as a deemed disposition AT THE PROJECTION HORIZON, via the same estate path as max_after_tax_estate: it treats the horizon as the date of death, so it does not model a pre-death drawdown that would spread that income over lower-bracket years -> net_benefit ranking figure (the default objective, and the console headline) [unknown] (#290)
- net_benefit prices the registered balances (issue #290) and the SM sleeve (issue #1034) via the estate code path, so the spousal-rollover election MOVES it; but it still prices the non-reg pot with its own marginal_rate (not the estate's progressive stacking + rollover), and it does not price TFSA / principal-residence / life-insurance at death at all -- so those estate elections remain inert; rank on max_after_tax_estate to see the FULL estate priced -> net_benefit ranking figure (the default objective, and the console headline) -- its partial blindness to the /estate election levers specifically [unknown] (#672)
- #1034 closed the SM sleeve's UNTAXED terminal gain but left a residual pro-leverage bias: net_benefit prices the SM sleeve's deemed disposition via the estate path (split across two terminal returns, progressive terminal-YEAR indexed brackets) but the non-reg pot via its own flat marginal_rate on ONE household return against START-year brackets -- so an IDENTICAL dollar of accrued gain is worth roughly 5% more inside the SM sleeve than outside it (measured: a $700k/$500k pot scores ~$674k as the sleeve vs ~$664k as non-reg, a ~$10k gap on a $200k gain). The two pots use different bases, not one; the inconsistency is not conservatively biased -- it favours leverage -> net_benefit ranking figure (the default objective) -- the residual cross-pot basis inconsistency that still tilts it toward leverage [unknown] (#1034)
- An RRSP contribution exceeded the deduction that could still reduce that year's tax, so the excess was carried forward undeducted and is claimed in later years at a PROJECTED income and rate -- not refunded in the contribution year -> rrsp_tax_savings (the RRSP refund) in the years after the carry, and any ranking that sums it [unknown] (#286)
  - year 15: RRSP contributions exceeded the deduction still useful against that year's taxable income; $4,973 was carried forward undeducted (not refunded that year)
  - largest year-end carry-forward: $10,045
- RRSP contributions already made but not yet deducted were not declared, so the deduction ledger starts empty: any carried-forward deduction on the Notice of Assessment is missing from the projection -> rrsp_tax_savings (the RRSP refund) in the early years [understates] (#286)
  - primary: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
  - spouse: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
- The RRSP refund is the bracket tax the deduction removes from the contributor's taxable income, before non-refundable credits (basic personal amount, etc.): at low income, where credits already bring the tax to zero, the modelled refund is too high -> rrsp_tax_savings (the RRSP refund) for a low-income contributor [overstates] (#286)
- Withdrawals from a LIF are taxed as the first adult's income, whoever owns the account -> retirement tax and OAS recovery, and every balance that follows from them [unknown] (#602)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,348,412 |
| Fill Registered Room No No | $8,747,039 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,348,412 | $0 | Fill Registered Room |
| No | No | $0 | $8,747,039 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,348,412 | $14,992,303 | $15,716,960 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,195,917 | $14,820,980 | $15,545,636 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,070,827 | $14,683,509 | $15,408,165 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,694,344 | $14,976,114 | $15,700,771 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,694,344 | $14,976,114 | $15,700,771 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,596,447 | $14,876,167 | $15,600,823 | $724,657 |  |
| 7 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,491,967 | $13,939,979 | $14,686,542 | $746,563 |  |
| 8 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,356,833 | $13,787,318 | $14,533,881 | $746,563 |  |
| 9 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,262,278 | $13,653,238 | $14,399,801 | $746,563 |  |
| 10 | smith_deduct_later | 80.0% | $10,880,638 | $13,971,855 | $14,718,418 | $746,563 |  |
| 11 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,880,638 | $13,971,855 | $14,718,418 | $746,563 |  |
| 12 | readvance_priority | 80.0% | $10,876,623 | $13,992,287 | $14,738,850 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,534,418 | $12,956,019 | $13,680,676 | $724,657 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,476,217 | $12,872,965 | $13,597,622 | $724,657 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,391,574 | $12,795,044 | $13,519,701 | $724,657 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,005 | $228,207 | $197,309 | $30,898 | $40,280 | $0 | $969,468 | $529,642 | $439,825 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $124,085 | $27,408 | $96,677 | $36,449 | $265,487 | $223,731 | $41,756 | $42,697 | $0 | $1,114,899 | $526,588 | $588,311 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $145,866 | $36,324 | $109,542 | $42,080 | $296,898 | $242,671 | $54,227 | $45,259 | $0 | $1,254,522 | $523,322 | $731,199 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $168,842 | $45,851 | $122,991 | $47,406 | $318,574 | $250,480 | $68,095 | $47,974 | $0 | $1,388,434 | $520,000 | $868,434 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $192,325 | $56,068 | $136,258 | $53,067 | $341,438 | $258,477 | $82,961 | $50,853 | $0 | $1,530,265 | $520,000 | $1,010,265 |
| 6 | $753,488 | $435,512 | $106,510 | $211,465 | $220,392 | $67,016 | $153,375 | $42,188 | $370,058 | $271,079 | $98,979 | $53,904 | $0 | $1,687,148 | $520,000 | $1,167,148 |
| 7 | $820,676 | $480,153 | $114,148 | $226,375 | $245,632 | $78,639 | $166,993 | $29,813 | $392,813 | $276,680 | $116,133 | $57,138 | $0 | $1,831,198 | $520,000 | $1,311,198 |
| 8 | $901,557 | $534,084 | $120,860 | $246,613 | $278,682 | $91,182 | $187,500 | $15,801 | $424,297 | $289,679 | $134,618 | $60,566 | $0 | $2,007,289 | $520,000 | $1,487,289 |
| 9 | $988,236 | $592,189 | $127,967 | $268,081 | $311,005 | $104,599 | $206,406 | $0 | $460,294 | $305,740 | $154,554 | $64,200 | $0 | $2,194,816 | $520,000 | $1,674,816 |
| 10 | $1,063,358 | $637,018 | $135,491 | $290,850 | $342,104 | $118,942 | $223,162 | $0 | $494,593 | $318,446 | $176,147 | $68,052 | $0 | $2,387,560 | $520,000 | $1,867,560 |
| 11 | $1,142,995 | $684,540 | $143,458 | $314,997 | $374,928 | $134,268 | $240,660 | $0 | $530,786 | $331,464 | $199,321 | $72,135 | $0 | $2,592,602 | $520,000 | $2,072,602 |
| 12 | $1,227,413 | $734,914 | $151,893 | $340,606 | $409,568 | $150,636 | $258,932 | $0 | $568,974 | $344,811 | $224,163 | $76,463 | $0 | $2,810,691 | $520,000 | $2,290,691 |
| 13 | $1,316,897 | $788,311 | $160,825 | $367,762 | $446,126 | $168,108 | $278,018 | $0 | $609,267 | $358,504 | $250,763 | $81,051 | $0 | $3,042,625 | $520,000 | $2,522,625 |
| 14 | $1,411,745 | $844,907 | $170,281 | $396,557 | $484,759 | $186,752 | $298,007 | $0 | $652,175 | $372,956 | $279,220 | $85,914 | $0 | $3,290,024 | $520,000 | $2,770,024 |
| 15 | $1,500,126 | $897,747 | $180,294 | $422,086 | $515,247 | $199,203 | $316,045 | $0 | $692,007 | $382,655 | $309,352 | $91,069 | $0 | $3,476,133 | $520,000 | $2,956,133 |
| 16 | $1,593,811 | $953,756 | $190,895 | $449,160 | $547,530 | $212,399 | $335,132 | $0 | $734,146 | $392,826 | $341,320 | $96,533 | $0 | $3,659,981 | $503,074 | $3,156,907 |
| 17 | $1,566,319 | $935,233 | $155,515 | $475,570 | $578,740 | $224,506 | $354,234 | $0 | $763,461 | $388,371 | $375,091 | $102,325 | $0 | $3,736,685 | $493,692 | $3,242,993 |
| 18 | $1,537,210 | $914,129 | $119,547 | $503,534 | $611,728 | $237,302 | $374,425 | $0 | $760,402 | $350,192 | $410,210 | $108,465 | $0 | $3,784,700 | $454,675 | $3,330,025 |
| 19 | $1,506,389 | $890,262 | $82,986 | $533,142 | $646,596 | $250,829 | $395,768 | $0 | $803,291 | $358,102 | $445,189 | $114,973 | $0 | $3,881,524 | $457,008 | $3,424,516 |
| 20 | $1,503,403 | $872,347 | $66,566 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $848,599 | $366,459 | $482,140 | $121,871 | $0 | $4,013,433 | $459,509 | $3,553,924 |
| 21 | $1,500,240 | $851,795 | $50,763 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $896,463 | $375,288 | $521,175 | $129,183 | $0 | $4,152,829 | $462,193 | $3,690,637 |
| 22 | $1,525,916 | $839,341 | $53,748 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $947,027 | $384,614 | $562,413 | $136,934 | $0 | $4,329,162 | $465,070 | $3,864,092 |
| 23 | $1,553,100 | $826,156 | $56,909 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $1,000,442 | $394,466 | $605,976 | $145,150 | $0 | $4,515,563 | $468,157 | $4,047,406 |
| 24 | $1,581,884 | $812,194 | $60,255 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,056,871 | $404,874 | $651,996 | $153,860 | $0 | $4,712,608 | $471,467 | $4,241,141 |
| 25 | $1,612,359 | $797,413 | $63,798 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,116,482 | $415,869 | $700,612 | $163,091 | $0 | $4,920,904 | $475,017 | $4,445,887 |
| 26 | $1,644,627 | $781,761 | $67,549 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,179,455 | $427,485 | $751,971 | $172,877 | $0 | $5,141,095 | $478,824 | $4,662,270 |
| 27 | $1,678,792 | $765,190 | $71,521 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,245,980 | $439,755 | $806,225 | $183,249 | $0 | $5,373,859 | $482,908 | $4,890,951 |
| 28 | $1,686,952 | $767,868 | $75,726 | $843,358 | $1,064,898 | $413,097 | $651,801 | $0 | $1,337,075 | $473,535 | $863,541 | $0 | $194,244 | $5,612,719 | $487,288 | $5,125,431 |
| 29 | $1,692,976 | $769,481 | $80,179 | $843,316 | $1,125,598 | $436,644 | $688,954 | $0 | $1,442,873 | $517,827 | $925,046 | $0 | $195,027 | $5,861,235 | $491,985 | $5,369,250 |
| 30 | $1,696,670 | $769,942 | $84,894 | $841,834 | $1,189,757 | $461,532 | $728,224 | $0 | $1,556,838 | $565,419 | $991,418 | $0 | $195,566 | $6,123,058 | $497,022 | $5,626,036 |
| 31 | $1,697,846 | $769,172 | $89,885 | $838,789 | $1,257,573 | $487,840 | $769,733 | $0 | $1,679,473 | $616,440 | $1,063,033 | $0 | $195,836 | $6,398,919 | $502,425 | $5,896,494 |
| 32 | $1,696,327 | $767,096 | $95,171 | $834,060 | $1,329,254 | $515,646 | $813,608 | $0 | $1,811,295 | $671,006 | $1,140,288 | $0 | $195,816 | $6,689,598 | $508,220 | $6,181,378 |
| 33 | $1,691,946 | $763,644 | $100,767 | $827,535 | $1,405,022 | $545,038 | $859,984 | $0 | $1,952,830 | $729,222 | $1,223,608 | $0 | $195,485 | $6,995,921 | $514,434 | $6,481,486 |
| 34 | $1,684,552 | $758,756 | $106,692 | $819,104 | $1,485,108 | $576,105 | $909,003 | $0 | $2,104,613 | $791,174 | $1,313,438 | $0 | $194,822 | $7,318,771 | $521,100 | $6,797,672 |
| 35 | $1,674,012 | $752,383 | $112,965 | $808,664 | $1,569,759 | $608,943 | $960,816 | $0 | $2,267,188 | $856,938 | $1,410,250 | $0 | $193,811 | $7,659,088 | $528,248 | $7,130,840 |
| 36 | $1,660,214 | $744,483 | $119,608 | $796,123 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,441,107 | $926,566 | $1,514,541 | $0 | $192,435 | $8,017,871 | $535,915 | $7,481,957 |
| 37 | $1,642,992 | $734,953 | $126,641 | $781,398 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,626,984 | $1,000,152 | $1,626,832 | $0 | $190,682 | $8,396,167 | $544,137 | $7,852,030 |
| 38 | $1,622,287 | $723,782 | $134,087 | $764,417 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,825,380 | $1,077,707 | $1,747,673 | $0 | $188,540 | $8,795,111 | $552,956 | $8,242,155 |
| 39 | $1,598,047 | $711,044 | $141,971 | $745,032 | $1,959,445 | $760,111 | $1,199,334 | $0 | $3,036,874 | $1,159,234 | $1,877,641 | $0 | $186,003 | $9,215,906 | $562,414 | $8,653,492 |
| 40 | $1,570,202 | $696,680 | $150,319 | $723,202 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,262,106 | $1,244,769 | $2,017,337 | $0 | $183,046 | $9,659,815 | $572,558 | $9,087,257 |
| 41 | $1,538,874 | $680,727 | $159,158 | $698,989 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,501,581 | $1,334,187 | $2,167,394 | $0 | $179,671 | $10,128,230 | $583,437 | $9,544,793 |
| 42 | $1,503,976 | $663,164 | $168,517 | $672,296 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,755,982 | $1,427,515 | $2,328,467 | $0 | $175,901 | $10,622,574 | $595,105 | $10,027,469 |
| 43 | $1,465,623 | $644,065 | $178,425 | $643,133 | $2,445,868 | $948,805 | $1,497,063 | $0 | $4,025,901 | $1,524,660 | $2,501,242 | $0 | $171,725 | $11,144,391 | $607,619 | $10,536,772 |
| 44 | $1,423,816 | $623,455 | $188,917 | $611,445 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,312,034 | $1,625,601 | $2,686,433 | $0 | $167,156 | $11,695,293 | $621,040 | $11,074,253 |
| 45 | $1,378,820 | $601,509 | $200,025 | $577,286 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,614,933 | $1,730,146 | $2,884,787 | $0 | $162,196 | $12,277,042 | $635,434 | $11,641,608 |
| 46 | $1,330,728 | $578,291 | $211,787 | $540,651 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,935,300 | $1,838,226 | $3,097,074 | $0 | $156,867 | $12,891,463 | $650,872 | $12,240,591 |
| 47 | $1,279,896 | $553,945 | $224,240 | $501,712 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,273,698 | $1,949,600 | $3,324,097 | $0 | $151,181 | $13,540,545 | $667,429 | $12,873,116 |
| 48 | $1,226,449 | $528,519 | $237,425 | $460,505 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,630,881 | $2,064,193 | $3,566,688 | $0 | $145,188 | $14,226,337 | $685,186 | $13,541,150 |
| 49 | $1,170,693 | $502,146 | $251,385 | $417,162 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $6,007,538 | $2,181,830 | $3,825,708 | $0 | $138,909 | $14,951,041 | $704,231 | $14,246,809 |
| 50 | $1,112,840 | $474,979 | $266,167 | $371,694 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,404,469 | $2,302,414 | $4,102,055 | $0 | $132,387 | $15,716,960 | $724,657 | $14,992,303 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $264 | $1,046 | $2,922 | $0 | 55.18% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $17,811 | $933 | $541 | $2,140 | $3,396 | $0 | 53.28% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $1,045 | $833 | $3,285 | $3,916 | $0 | 53.43% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,165 | $1,153 | $4,482 | $4,491 | $0 | 54.18% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,296 | $1,493 | $5,734 | $5,106 | $0 | 54.86% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $13,848 | $1,434 | $1,835 | $7,043 | $5,777 | $0 | 55.72% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $9,932 | $1,582 | $2,215 | $8,413 | $6,570 | $0 | 57.41% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $13,371 | $1,759 | $2,636 | $9,846 | $7,389 | $0 | 58.57% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $13,497 | $1,956 | $3,091 | $11,344 | $8,260 | $0 | 59.60% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $2,157 | $3,573 | $12,912 | $9,186 | $0 | 60.54% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $2,341 | $3,948 | $14,551 | $10,169 | $0 | 61.39% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $2,535 | $4,324 | $16,266 | $11,210 | $0 | 62.19% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $2,740 | $4,689 | $18,059 | $12,313 | $0 | 62.94% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $2,958 | $5,002 | $19,935 | $13,480 | $0 | 63.64% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $3,160 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,358 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,555 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,616 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,680 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,747 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,854 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,968 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,122 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,285 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,458 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,640 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,833 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,037 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,219 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,408 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,605 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,810 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,023 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,245 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,477 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,718 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,970 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,233 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,508 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,796 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,098 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,414 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,747 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,096 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,464 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,853 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,262 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,695 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,153 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,638 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

## Runway — Months to Insolvency After the Income Shock

The headline is a *labelled interpolation* inside an honest bracket (the engine steps in years; ~N mo is a point estimate, [lo–hi] the range). `>=N mo (survives)` = the cushion outlasts the horizon.

| Scenario | Runway | Stress begins | Caveats |
| --- | --- | --- | --- |
| Primary promoted to director | >=160 mo (survives working life) | ~0 mo | — |
| Stay at current jobs | n/a (no shock) | — | — |
| Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | >=160 mo (survives working life) | ~0 mo | — |

Runway UNDERSTATES reality: all spend is treated as rigid and contributions are counted as committed — a household in real distress stops both, so the true runway is longer. See the model-fidelity section.

## Per-Member Savings Plan

### Primary — income $118,000

| Account | Balance | Contribution Room |
| --- | --- | --- |
| RRSP | $210,000 | $42,000 |
| TFSA | $71,000 | $18,000 |

### Spouse — income $96,000

| Account | Balance | Contribution Room |
| --- | --- | --- |
| RRSP | $95,000 | $31,000 |
| TFSA | $54,000 | $26,000 |
| FHSA | $12,000 | $0 |

### child_a

_No registered accounts modelled._

### child_b

_No registered accounts modelled._

_Generated by lifedraft scenario enumerator — 24 scenarios evaluated._
