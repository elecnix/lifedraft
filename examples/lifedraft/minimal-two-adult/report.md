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
- Declared RRSP contributions exceeded the contributor's room and the engine REFUSED the excess: the money booked $0 -- it entered no account, spilled nowhere, and stayed in no cash line. The output shows a plan whose contributions were not all made -> any plan or ranking that assumes the declared RRSP contributions were made; the household's real-world contribution would either sit unsheltered or trigger the CRA's 1%-per-month excess-contribution tax (T1-OVP) [unknown] (#170)
  - first refused contribution in year 2
  - $0 of declared SPOUSAL RRSP contributions were refused (the contributor's pool was exhausted)
  - the refused amounts were NOT redirected -- they entered no account; a plan reading these contributions as made is wrong
- An RRSP contribution exceeded the deduction that could still reduce that year's tax, so the excess was carried forward undeducted and is claimed in later years at a PROJECTED income and rate -- not refunded in the contribution year -> rrsp_tax_savings (the RRSP refund) in the years after the carry, and any ranking that sums it [unknown] (#286)
  - year 15: RRSP contributions exceeded the deduction still useful against that year's taxable income; $4,973 was carried forward undeducted (not refunded that year)
  - largest year-end carry-forward: $10,045
- RRSP contributions already made but not yet deducted were not declared, so the deduction ledger starts empty: any carried-forward deduction on the Notice of Assessment is missing from the projection -> rrsp_tax_savings (the RRSP refund) in the early years [understates] (#286)
  - primary: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
  - spouse: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
- The RRSP refund is the bracket tax the deduction removes from the contributor's taxable income, before non-refundable credits (basic personal amount, etc.): at low income, where credits already bring the tax to zero, the modelled refund is too high -> rrsp_tax_savings (the RRSP refund) for a low-income contributor [overstates] (#286)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $11,875,206 |
| Fill Registered Room No No | $8,346,646 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $11,875,206 | $0 | Fill Registered Room |
| No | No | $0 | $8,346,646 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,875,206 | $14,449,775 | $15,174,432 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,721,664 | $14,277,781 | $15,002,438 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,674,688 | $14,216,786 | $14,941,443 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,293,159 | $14,514,923 | $15,239,580 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,293,159 | $14,514,923 | $15,239,580 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,171,592 | $14,388,065 | $15,112,722 | $724,657 |  |
| 7 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,021,516 | $13,400,468 | $14,147,031 | $746,563 |  |
| 8 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,887,824 | $13,249,950 | $13,996,513 | $746,563 |  |
| 9 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $10,862,966 | $13,182,585 | $13,929,148 | $746,563 |  |
| 10 | smith_deduct_later | 80.0% | $10,474,077 | $13,504,048 | $14,250,612 | $746,563 |  |
| 11 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,474,077 | $13,504,048 | $14,250,612 | $746,563 |  |
| 12 | readvance_priority | 80.0% | $10,450,456 | $13,502,091 | $14,248,654 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,055,748 | $12,411,421 | $13,157,984 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,988,938 | $12,314,963 | $13,061,526 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,913,442 | $12,251,614 | $12,998,177 | $746,563 |  |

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
| 28 | $1,684,863 | $765,028 | $76,517 | $843,318 | $1,064,898 | $413,097 | $651,801 | $0 | $1,293,051 | $445,628 | $847,423 | $0 | $183,249 | $5,555,610 | $487,288 | $5,068,323 |
| 29 | $1,690,884 | $766,634 | $81,016 | $843,234 | $1,125,598 | $436,644 | $688,954 | $0 | $1,388,648 | $481,745 | $906,904 | $0 | $183,988 | $5,793,879 | $491,985 | $5,301,894 |
| 30 | $1,694,579 | $767,094 | $85,780 | $841,705 | $1,189,757 | $461,532 | $728,224 | $0 | $1,491,630 | $520,849 | $970,781 | $0 | $184,496 | $6,044,690 | $497,022 | $5,547,667 |
| 31 | $1,695,760 | $766,327 | $90,823 | $838,609 | $1,257,573 | $487,840 | $769,733 | $0 | $1,602,450 | $563,054 | $1,039,396 | $0 | $184,751 | $6,308,725 | $502,425 | $5,806,300 |
| 32 | $1,694,248 | $764,258 | $96,164 | $833,826 | $1,329,254 | $515,646 | $813,608 | $0 | $1,721,573 | $608,464 | $1,113,109 | $0 | $184,732 | $6,586,713 | $508,220 | $6,078,493 |
| 33 | $1,689,879 | $760,819 | $101,818 | $827,242 | $1,405,022 | $545,038 | $859,984 | $0 | $1,849,472 | $657,170 | $1,192,301 | $0 | $184,419 | $6,879,432 | $514,434 | $6,364,997 |
| 34 | $1,682,502 | $755,950 | $107,805 | $818,747 | $1,485,108 | $576,105 | $909,003 | $0 | $1,986,630 | $709,253 | $1,277,377 | $0 | $183,795 | $7,187,711 | $521,100 | $6,666,611 |
| 35 | $1,671,982 | $749,600 | $114,144 | $808,238 | $1,569,759 | $608,943 | $960,816 | $0 | $2,133,536 | $764,774 | $1,368,762 | $0 | $182,841 | $7,512,436 | $528,248 | $6,984,188 |
| 36 | $1,658,208 | $741,729 | $120,856 | $795,623 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,290,687 | $823,783 | $1,466,905 | $0 | $181,543 | $7,854,553 | $535,915 | $7,318,638 |
| 37 | $1,641,015 | $732,235 | $127,962 | $780,819 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,458,641 | $886,365 | $1,572,276 | $0 | $179,889 | $8,215,054 | $544,137 | $7,670,917 |
| 38 | $1,620,343 | $721,105 | $135,486 | $763,752 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,637,902 | $952,528 | $1,685,374 | $0 | $177,868 | $8,595,018 | $552,956 | $8,042,062 |
| 39 | $1,596,142 | $708,413 | $143,453 | $744,275 | $1,959,445 | $760,111 | $1,199,334 | $0 | $2,828,994 | $1,022,277 | $1,806,717 | $0 | $175,474 | $8,995,592 | $562,414 | $8,433,177 |
| 40 | $1,568,338 | $694,103 | $151,888 | $722,347 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,032,483 | $1,095,632 | $1,936,851 | $0 | $172,685 | $9,417,967 | $572,558 | $8,845,409 |
| 41 | $1,537,057 | $678,208 | $160,819 | $698,029 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,248,819 | $1,172,474 | $2,076,345 | $0 | $169,501 | $9,863,481 | $583,437 | $9,280,043 |
| 42 | $1,502,210 | $660,711 | $170,275 | $671,224 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,478,639 | $1,252,848 | $2,225,791 | $0 | $165,944 | $10,333,508 | $595,105 | $9,738,403 |
| 43 | $1,463,911 | $641,682 | $180,287 | $641,942 | $2,445,868 | $948,805 | $1,497,063 | $0 | $3,722,465 | $1,336,657 | $2,385,808 | $0 | $162,004 | $10,829,523 | $607,619 | $10,221,904 |
| 44 | $1,422,164 | $621,148 | $190,888 | $610,127 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $3,980,933 | $1,423,891 | $2,557,042 | $0 | $157,695 | $11,353,077 | $621,040 | $10,732,037 |
| 45 | $1,377,230 | $599,284 | $202,112 | $575,834 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,254,523 | $1,514,358 | $2,740,165 | $0 | $153,015 | $11,905,861 | $635,434 | $11,270,427 |
| 46 | $1,329,204 | $576,152 | $213,997 | $539,055 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,543,879 | $1,608,006 | $2,935,873 | $0 | $147,988 | $12,489,638 | $650,872 | $11,838,766 |
| 47 | $1,278,440 | $551,896 | $226,580 | $499,965 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $4,849,491 | $1,704,600 | $3,144,891 | $0 | $142,623 | $13,106,324 | $667,429 | $12,438,895 |
| 48 | $1,225,064 | $526,564 | $239,903 | $458,597 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,172,064 | $1,804,097 | $3,367,968 | $0 | $136,970 | $13,757,917 | $685,186 | $13,072,731 |
| 49 | $1,169,381 | $500,288 | $254,009 | $415,084 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $5,512,213 | $1,906,330 | $3,605,883 | $0 | $131,047 | $14,446,541 | $704,231 | $13,742,310 |
| 50 | $1,111,604 | $473,222 | $268,945 | $369,437 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $5,870,671 | $2,011,226 | $3,859,444 | $0 | $124,893 | $15,174,432 | $724,657 | $14,449,775 |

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
