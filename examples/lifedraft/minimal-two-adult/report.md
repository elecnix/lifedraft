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
- Some RRSP contributions were deducted after the year they were made, or never, because they exceeded the deduction that could still reduce that year's tax or the plan delayed them past the projection's end. A later claim uses a PROJECTED income and rate -- not refunded in the contribution year -> rrsp_tax_savings (the RRSP refund) in the years after the carry, and any ranking that sums it [unknown] (#286)
  - year 14: more RRSP deductions were waiting than that year's taxable income could use; $81,428 was carried forward undeducted (not refunded that year)
  - largest year-end carry-forward: $87,455
- RRSP contributions already made but not yet deducted were not declared, so the deduction ledger starts empty: any carried-forward deduction on the Notice of Assessment is missing from the projection -> rrsp_tax_savings (the RRSP refund) in the early years [understates] (#286)
  - primary: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
  - spouse: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
- The RRSP refund is the bracket tax the deduction removes from the contributor's taxable income, before non-refundable credits (basic personal amount, etc.): at low income, where credits already bring the tax to zero, the modelled refund is too high -> rrsp_tax_savings (the RRSP refund) for a low-income contributor [overstates] (#286)
- Withdrawals from a LIF are taxed as the first adult's income, whoever owns the account -> retirement tax and OAS recovery, and every balance that follows from them [unknown] (#602)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,357,225 |
| Fill Registered Room No No | $8,745,605 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,357,225 | $0 | Fill Registered Room |
| No | No | $0 | $8,745,605 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,357,225 | $15,003,337 | $15,727,994 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,208,852 | $14,837,021 | $15,561,678 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,071,753 | $14,686,792 | $15,411,449 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,694,123 | $14,978,726 | $15,703,383 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,694,123 | $14,978,726 | $15,703,383 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,596,344 | $14,878,030 | $15,602,686 | $724,657 |  |
| 7 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,501,700 | $13,952,049 | $14,698,612 | $746,563 |  |
| 8 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,367,794 | $13,800,867 | $14,547,430 | $746,563 |  |
| 9 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,263,662 | $13,657,090 | $14,403,653 | $746,563 |  |
| 10 | smith_deduct_later | 80.0% | $10,881,135 | $13,975,370 | $14,721,933 | $746,563 |  |
| 11 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,881,135 | $13,975,370 | $14,721,933 | $746,563 |  |
| 12 | readvance_priority | 80.0% | $10,876,965 | $13,994,717 | $14,741,280 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,830,143 | $13,262,122 | $13,986,779 | $724,657 |  |
| 14 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,706,517 | $13,124,537 | $13,849,194 | $724,657 |  |
| 15 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,679,938 | $13,087,464 | $13,812,120 | $724,657 |  |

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
| 15 | $1,498,821 | $896,442 | $180,294 | $422,086 | $515,247 | $199,203 | $316,045 | $0 | $692,007 | $382,655 | $309,352 | $91,069 | $0 | $3,476,133 | $520,000 | $2,956,133 |
| 16 | $1,592,430 | $952,375 | $190,895 | $449,160 | $547,530 | $212,399 | $335,132 | $0 | $734,146 | $392,826 | $341,320 | $96,533 | $0 | $3,659,943 | $503,074 | $3,156,869 |
| 17 | $1,566,583 | $933,770 | $157,242 | $475,570 | $578,740 | $224,506 | $354,234 | $0 | $765,019 | $389,928 | $375,091 | $102,325 | $0 | $3,738,506 | $493,692 | $3,244,815 |
| 18 | $1,537,583 | $912,580 | $121,470 | $503,534 | $611,728 | $237,302 | $374,425 | $0 | $761,978 | $351,697 | $410,282 | $108,465 | $0 | $3,786,651 | $454,675 | $3,331,976 |
| 19 | $1,506,879 | $888,622 | $85,116 | $533,142 | $646,596 | $250,829 | $395,768 | $0 | $804,880 | $359,547 | $445,333 | $114,973 | $0 | $3,883,603 | $457,008 | $3,426,595 |
| 20 | $1,504,015 | $870,610 | $68,915 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $850,203 | $367,845 | $482,357 | $121,871 | $0 | $4,015,649 | $459,509 | $3,556,140 |
| 21 | $1,500,983 | $849,956 | $53,345 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $898,081 | $376,615 | $521,466 | $129,183 | $0 | $4,155,190 | $462,193 | $3,692,998 |
| 22 | $1,526,796 | $837,489 | $56,481 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $948,660 | $385,882 | $562,778 | $136,934 | $0 | $4,331,676 | $465,070 | $3,866,606 |
| 23 | $1,554,127 | $824,288 | $59,802 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $1,002,092 | $395,675 | $606,417 | $145,150 | $0 | $4,518,240 | $468,157 | $4,050,083 |
| 24 | $1,583,065 | $810,312 | $63,319 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,058,537 | $406,025 | $652,513 | $153,860 | $0 | $4,715,456 | $471,467 | $4,243,989 |
| 25 | $1,613,705 | $795,513 | $67,042 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,118,166 | $416,961 | $701,206 | $163,091 | $0 | $4,923,934 | $475,017 | $4,448,917 |
| 26 | $1,646,146 | $779,845 | $70,984 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,181,159 | $428,517 | $752,641 | $172,877 | $0 | $5,144,317 | $478,824 | $4,665,492 |
| 27 | $1,680,494 | $763,255 | $75,158 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,247,704 | $440,729 | $806,974 | $183,249 | $0 | $5,377,284 | $482,908 | $4,894,376 |
| 28 | $1,688,669 | $765,926 | $79,577 | $843,166 | $1,064,898 | $413,097 | $651,801 | $0 | $1,338,959 | $474,590 | $864,369 | $0 | $194,244 | $5,616,320 | $487,288 | $5,129,032 |
| 29 | $1,694,707 | $767,535 | $84,256 | $842,916 | $1,125,598 | $436,644 | $688,954 | $0 | $1,444,928 | $518,967 | $925,961 | $0 | $195,027 | $5,865,020 | $491,985 | $5,373,036 |
| 30 | $1,698,412 | $767,995 | $89,211 | $841,206 | $1,189,757 | $461,532 | $728,224 | $0 | $1,559,075 | $566,648 | $992,428 | $0 | $195,566 | $6,127,038 | $497,022 | $5,630,016 |
| 31 | $1,699,598 | $767,227 | $94,456 | $837,915 | $1,257,573 | $487,840 | $769,733 | $0 | $1,681,906 | $617,761 | $1,064,145 | $0 | $195,836 | $6,403,104 | $502,425 | $5,900,679 |
| 32 | $1,698,086 | $765,156 | $100,010 | $832,920 | $1,329,254 | $515,646 | $813,608 | $0 | $1,813,936 | $672,423 | $1,141,513 | $0 | $195,816 | $6,693,998 | $508,220 | $6,185,778 |
| 33 | $1,693,710 | $761,713 | $105,891 | $826,107 | $1,405,022 | $545,038 | $859,984 | $0 | $1,955,693 | $730,739 | $1,224,954 | $0 | $195,485 | $7,000,548 | $514,434 | $6,486,114 |
| 34 | $1,686,319 | $756,838 | $112,117 | $817,364 | $1,485,108 | $576,105 | $909,003 | $0 | $2,107,712 | $792,797 | $1,314,916 | $0 | $194,822 | $7,323,638 | $521,100 | $6,802,538 |
| 35 | $1,675,778 | $750,480 | $118,710 | $806,589 | $1,569,759 | $608,943 | $960,816 | $0 | $2,270,540 | $858,670 | $1,411,870 | $0 | $193,811 | $7,664,207 | $528,248 | $7,135,958 |
| 36 | $1,661,977 | $742,600 | $125,690 | $793,687 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,444,728 | $928,413 | $1,516,315 | $0 | $192,435 | $8,023,255 | $535,915 | $7,487,340 |
| 37 | $1,644,748 | $733,095 | $133,080 | $778,573 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,630,891 | $1,002,118 | $1,628,773 | $0 | $190,682 | $8,401,831 | $544,137 | $7,857,693 |
| 38 | $1,624,033 | $721,952 | $140,906 | $761,176 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,829,591 | $1,079,798 | $1,749,794 | $0 | $188,540 | $8,801,069 | $552,956 | $8,248,113 |
| 39 | $1,599,780 | $709,245 | $149,191 | $741,344 | $1,959,445 | $760,111 | $1,199,334 | $0 | $3,041,410 | $1,161,455 | $1,879,955 | $0 | $186,003 | $9,222,175 | $562,414 | $8,659,760 |
| 40 | $1,571,917 | $694,919 | $157,963 | $719,035 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,266,986 | $1,247,126 | $2,019,860 | $0 | $183,046 | $9,666,410 | $572,558 | $9,093,852 |
| 41 | $1,540,568 | $679,005 | $167,251 | $694,312 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,506,827 | $1,336,685 | $2,170,141 | $0 | $179,671 | $10,135,170 | $583,437 | $9,551,733 |
| 42 | $1,505,646 | $661,487 | $177,086 | $667,074 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,761,616 | $1,430,161 | $2,331,455 | $0 | $175,901 | $10,629,878 | $595,105 | $10,034,773 |
| 43 | $1,467,264 | $642,436 | $187,498 | $637,330 | $2,445,868 | $948,805 | $1,497,063 | $0 | $4,031,947 | $1,527,457 | $2,504,490 | $0 | $171,725 | $11,152,079 | $607,619 | $10,544,460 |
| 44 | $1,425,426 | $621,878 | $198,523 | $605,025 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,318,517 | $1,628,558 | $2,689,959 | $0 | $167,156 | $11,703,385 | $621,040 | $11,082,344 |
| 45 | $1,380,394 | $599,988 | $210,197 | $570,209 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,621,878 | $1,733,267 | $2,888,611 | $0 | $162,196 | $12,285,560 | $635,434 | $11,650,126 |
| 46 | $1,332,261 | $576,828 | $222,556 | $532,877 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,942,736 | $1,841,518 | $3,101,217 | $0 | $156,867 | $12,900,431 | $650,872 | $12,249,559 |
| 47 | $1,281,385 | $552,544 | $235,642 | $493,199 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,281,652 | $1,953,069 | $3,328,583 | $0 | $151,181 | $13,549,988 | $667,429 | $12,882,559 |
| 48 | $1,227,890 | $527,182 | $249,498 | $451,210 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,639,384 | $2,067,845 | $3,571,539 | $0 | $145,188 | $14,236,282 | $685,186 | $13,551,096 |
| 49 | $1,172,084 | $500,876 | $264,169 | $407,040 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $6,016,622 | $2,185,671 | $3,830,951 | $0 | $138,909 | $14,961,516 | $704,231 | $14,257,285 |
| 50 | $1,114,178 | $473,778 | $279,702 | $360,698 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,414,166 | $2,306,450 | $4,107,715 | $0 | $132,387 | $15,727,994 | $724,657 | $15,003,337 |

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
| 15 | 25.69% | 36.12% | -10.43% | $1,090 | $3,160 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,357 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $1,340 | $3,554 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,616 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,680 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,748 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,855 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,968 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,123 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,286 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,459 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,642 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,835 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,039 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,221 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,410 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,607 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,812 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,025 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,248 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,479 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,720 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,972 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,235 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,510 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,798 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,100 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,416 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,749 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,098 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,466 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,854 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,264 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,697 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,155 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,640 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
