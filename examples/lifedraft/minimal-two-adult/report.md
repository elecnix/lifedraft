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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,223,141 |
| Fill Registered Room No No | $8,589,234 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,223,141 | $0 | Fill Registered Room |
| No | No | $0 | $8,589,234 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,223,141 | $14,839,181 | $15,563,838 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,069,733 | $14,667,330 | $15,391,986 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,927,072 | $14,499,748 | $15,224,405 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,544,240 | $14,796,442 | $15,521,099 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,544,240 | $14,796,442 | $15,521,099 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,451,433 | $14,702,206 | $15,426,862 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,291,598 | $13,724,294 | $14,470,857 | $746,563 |  |
| 8 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,139,892 | $13,554,295 | $14,300,858 | $746,563 |  |
| 9 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,113,444 | $13,508,137 | $14,254,700 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $10,731,810 | $13,817,996 | $14,564,559 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,731,810 | $13,817,996 | $14,564,559 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $10,731,341 | $13,792,490 | $14,539,053 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,403,685 | $12,800,829 | $13,547,392 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,329,373 | $12,690,440 | $13,437,003 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,261,514 | $12,641,165 | $13,387,728 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,005 | $228,207 | $197,309 | $30,898 | $40,280 | $0 | $969,468 | $529,642 | $439,825 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $124,085 | $27,408 | $96,677 | $36,449 | $265,487 | $223,731 | $41,756 | $42,697 | $0 | $1,099,899 | $526,588 | $573,311 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $145,866 | $36,324 | $109,542 | $42,080 | $296,898 | $242,671 | $54,227 | $45,259 | $0 | $1,239,072 | $523,322 | $715,749 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $168,842 | $45,851 | $122,991 | $47,406 | $318,574 | $250,480 | $68,095 | $47,974 | $0 | $1,372,521 | $520,000 | $852,521 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $192,325 | $56,068 | $136,258 | $53,067 | $341,438 | $258,477 | $82,961 | $50,853 | $0 | $1,513,874 | $520,000 | $993,874 |
| 6 | $753,488 | $435,512 | $106,510 | $211,465 | $220,392 | $67,016 | $153,375 | $42,188 | $370,058 | $271,079 | $98,979 | $53,904 | $0 | $1,670,266 | $520,000 | $1,150,266 |
| 7 | $820,676 | $480,153 | $114,148 | $226,375 | $245,632 | $78,639 | $166,993 | $29,813 | $392,813 | $276,680 | $116,133 | $57,138 | $0 | $1,813,809 | $520,000 | $1,293,809 |
| 8 | $901,557 | $534,084 | $120,860 | $246,613 | $278,682 | $91,182 | $187,500 | $15,801 | $424,297 | $289,679 | $134,618 | $60,566 | $0 | $1,989,378 | $520,000 | $1,469,378 |
| 9 | $988,236 | $592,189 | $127,967 | $268,081 | $311,005 | $104,599 | $206,406 | $0 | $460,294 | $305,740 | $154,554 | $64,200 | $0 | $2,176,368 | $520,000 | $1,656,368 |
| 10 | $1,063,358 | $637,018 | $135,491 | $290,850 | $342,104 | $118,942 | $223,162 | $0 | $494,593 | $318,446 | $176,147 | $68,052 | $0 | $2,368,558 | $520,000 | $1,848,558 |
| 11 | $1,142,995 | $684,540 | $143,458 | $314,997 | $374,928 | $134,268 | $240,660 | $0 | $530,786 | $331,464 | $199,321 | $72,135 | $0 | $2,573,031 | $520,000 | $2,053,031 |
| 12 | $1,227,413 | $734,914 | $151,893 | $340,606 | $409,568 | $150,636 | $258,932 | $0 | $568,974 | $344,811 | $224,163 | $76,463 | $0 | $2,790,532 | $520,000 | $2,270,532 |
| 13 | $1,316,897 | $788,311 | $160,825 | $367,762 | $446,126 | $168,108 | $278,018 | $0 | $609,267 | $358,504 | $250,763 | $81,051 | $0 | $3,021,862 | $520,000 | $2,501,862 |
| 14 | $1,411,745 | $844,907 | $170,281 | $396,557 | $484,759 | $186,752 | $298,007 | $0 | $652,175 | $372,956 | $279,220 | $85,914 | $0 | $3,268,637 | $520,000 | $2,748,637 |
| 15 | $1,498,370 | $895,991 | $180,294 | $422,086 | $515,247 | $199,203 | $316,045 | $0 | $692,007 | $382,655 | $309,352 | $91,069 | $0 | $3,453,654 | $520,000 | $2,933,654 |
| 16 | $1,591,952 | $951,897 | $190,895 | $449,160 | $547,530 | $212,399 | $335,132 | $0 | $734,146 | $392,826 | $341,320 | $96,533 | $0 | $3,657,144 | $523,442 | $3,133,703 |
| 17 | $1,564,444 | $933,265 | $155,609 | $475,570 | $578,740 | $224,506 | $354,234 | $0 | $739,178 | $364,087 | $375,091 | $102,325 | $0 | $3,710,528 | $493,692 | $3,216,836 |
| 18 | $1,535,320 | $912,045 | $119,741 | $503,534 | $611,728 | $237,302 | $374,425 | $0 | $735,548 | $326,455 | $409,093 | $108,465 | $0 | $3,757,956 | $454,675 | $3,303,281 |
| 19 | $1,504,482 | $888,055 | $83,286 | $533,142 | $646,596 | $250,829 | $395,768 | $0 | $776,960 | $334,031 | $442,928 | $114,973 | $0 | $3,853,286 | $457,008 | $3,396,278 |
| 20 | $1,501,477 | $870,010 | $66,977 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $820,707 | $342,039 | $478,668 | $121,871 | $0 | $3,983,616 | $459,509 | $3,524,106 |
| 21 | $1,498,296 | $849,321 | $51,293 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $866,922 | $350,501 | $516,421 | $129,183 | $0 | $4,121,344 | $462,193 | $3,659,151 |
| 22 | $1,523,951 | $836,816 | $54,309 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $915,743 | $359,444 | $556,299 | $136,934 | $0 | $4,295,914 | $465,070 | $3,830,844 |
| 23 | $1,551,115 | $823,576 | $57,502 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $967,318 | $368,895 | $598,423 | $145,150 | $0 | $4,480,454 | $468,157 | $4,012,297 |
| 24 | $1,579,876 | $809,557 | $60,884 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,021,802 | $378,882 | $642,920 | $153,860 | $0 | $4,675,531 | $471,467 | $4,204,064 |
| 25 | $1,610,327 | $794,715 | $64,464 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,079,359 | $389,436 | $689,923 | $163,091 | $0 | $4,881,750 | $475,017 | $4,406,733 |
| 26 | $1,642,570 | $778,999 | $68,254 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,140,162 | $400,589 | $739,574 | $172,877 | $0 | $5,099,745 | $478,824 | $4,620,920 |
| 27 | $1,676,708 | $762,359 | $72,267 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,204,395 | $412,374 | $792,021 | $183,249 | $0 | $5,330,190 | $482,908 | $4,847,282 |
| 28 | $1,684,863 | $765,028 | $76,517 | $843,318 | $1,064,898 | $413,097 | $651,801 | $0 | $1,293,051 | $445,628 | $847,423 | $0 | $194,244 | $5,566,605 | $487,288 | $5,079,318 |
| 29 | $1,690,884 | $766,634 | $81,016 | $843,234 | $1,125,598 | $436,644 | $688,954 | $0 | $1,396,270 | $489,366 | $906,904 | $0 | $195,027 | $5,812,540 | $491,985 | $5,320,555 |
| 30 | $1,694,579 | $767,094 | $85,780 | $841,705 | $1,189,757 | $461,532 | $728,224 | $0 | $1,507,507 | $536,375 | $971,132 | $0 | $195,566 | $6,071,637 | $497,022 | $5,574,614 |
| 31 | $1,695,760 | $766,327 | $90,823 | $838,609 | $1,257,573 | $487,840 | $769,733 | $0 | $1,627,259 | $586,782 | $1,040,477 | $0 | $195,836 | $6,344,619 | $502,425 | $5,842,194 |
| 32 | $1,694,248 | $764,258 | $96,164 | $833,826 | $1,329,254 | $515,646 | $813,608 | $0 | $1,756,033 | $640,702 | $1,115,331 | $0 | $195,816 | $6,632,257 | $508,220 | $6,124,037 |
| 33 | $1,689,879 | $760,819 | $101,818 | $827,242 | $1,405,022 | $545,038 | $859,984 | $0 | $1,894,344 | $698,236 | $1,196,109 | $0 | $195,485 | $6,935,369 | $514,434 | $6,420,935 |
| 34 | $1,682,502 | $755,950 | $107,805 | $818,747 | $1,485,108 | $576,105 | $909,003 | $0 | $2,042,720 | $759,472 | $1,283,249 | $0 | $194,822 | $7,254,829 | $521,100 | $6,733,729 |
| 35 | $1,671,982 | $749,600 | $114,144 | $808,238 | $1,569,759 | $608,943 | $960,816 | $0 | $2,201,694 | $824,480 | $1,377,214 | $0 | $193,811 | $7,591,564 | $528,248 | $7,063,316 |
| 36 | $1,658,208 | $741,729 | $120,856 | $795,623 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,371,806 | $893,315 | $1,478,492 | $0 | $192,435 | $7,946,565 | $535,915 | $7,410,650 |
| 37 | $1,641,015 | $732,235 | $127,962 | $780,819 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,553,659 | $966,064 | $1,587,595 | $0 | $190,682 | $8,320,866 | $544,137 | $7,776,728 |
| 38 | $1,620,343 | $721,105 | $135,486 | $763,752 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,747,802 | $1,042,739 | $1,705,063 | $0 | $188,540 | $8,715,590 | $552,956 | $8,162,633 |
| 39 | $1,596,142 | $708,413 | $143,453 | $744,275 | $1,959,445 | $760,111 | $1,199,334 | $0 | $2,954,802 | $1,123,340 | $1,831,462 | $0 | $186,003 | $9,131,928 | $562,414 | $8,569,514 |
| 40 | $1,568,338 | $694,103 | $151,888 | $722,347 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,175,283 | $1,207,900 | $1,967,383 | $0 | $183,046 | $9,571,129 | $572,558 | $8,998,571 |
| 41 | $1,537,057 | $678,208 | $160,819 | $698,029 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,409,739 | $1,296,294 | $2,113,446 | $0 | $179,671 | $10,034,571 | $583,437 | $9,451,134 |
| 42 | $1,502,210 | $660,711 | $170,275 | $671,224 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,658,837 | $1,388,543 | $2,270,294 | $0 | $175,901 | $10,523,662 | $595,105 | $9,928,557 |
| 43 | $1,463,911 | $641,682 | $180,287 | $641,942 | $2,445,868 | $948,805 | $1,497,063 | $0 | $3,923,153 | $1,484,553 | $2,438,600 | $0 | $171,725 | $11,039,932 | $607,619 | $10,432,313 |
| 44 | $1,422,164 | $621,148 | $190,888 | $610,127 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,203,366 | $1,584,301 | $2,619,065 | $0 | $167,156 | $11,584,972 | $621,040 | $10,963,932 |
| 45 | $1,377,230 | $599,284 | $202,112 | $575,834 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,500,010 | $1,687,590 | $2,812,420 | $0 | $162,196 | $12,160,530 | $635,434 | $11,525,095 |
| 46 | $1,329,204 | $576,152 | $213,997 | $539,055 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,813,771 | $1,794,351 | $3,019,421 | $0 | $156,867 | $12,768,410 | $650,872 | $12,117,538 |
| 47 | $1,278,440 | $551,896 | $226,580 | $499,965 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,145,191 | $1,904,337 | $3,240,854 | $0 | $151,181 | $13,410,582 | $667,429 | $12,743,153 |
| 48 | $1,225,064 | $526,564 | $239,903 | $458,597 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,495,003 | $2,017,470 | $3,477,533 | $0 | $145,188 | $14,089,074 | $685,186 | $13,403,888 |
| 49 | $1,169,381 | $500,288 | $254,009 | $415,084 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $5,863,875 | $2,133,572 | $3,730,303 | $0 | $138,909 | $14,806,066 | $704,231 | $14,101,835 |
| 50 | $1,111,604 | $473,222 | $268,945 | $369,437 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,252,583 | $2,252,542 | $4,000,041 | $0 | $132,387 | $15,563,838 | $724,657 | $14,839,181 |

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
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,356 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,553 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,614 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,678 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,745 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,852 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,965 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,120 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,283 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,455 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,638 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,831 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,034 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,217 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,406 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,603 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,808 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,021 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,243 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,474 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,716 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,968 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,231 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,506 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,794 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,095 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,412 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,745 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,094 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,462 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,851 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,260 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,693 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,151 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,636 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
