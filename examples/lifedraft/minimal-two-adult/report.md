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
- The minimum a RRIF must pay out always goes by its owner's age. The choice to use a younger spouse's age, which lowers it, isn't modelled -> forced RRIF withdrawals of the older spouse, and the tax they bring [overstates] (#811)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,392,508 |
| Fill Registered Room No No | $8,833,753 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,392,508 | $0 | Fill Registered Room |
| No | No | $0 | $8,833,753 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,392,508 | $14,930,146 | $15,654,803 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,210,598 | $14,741,258 | $15,465,915 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,048,849 | $14,461,846 | $15,186,503 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,734,233 | $14,857,743 | $15,582,400 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,734,233 | $14,857,743 | $15,582,400 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,644,395 | $14,782,242 | $15,506,899 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,453,916 | $13,827,645 | $14,574,208 | $746,563 |  |
| 8 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,270,955 | $13,637,827 | $14,384,390 | $746,563 |  |
| 9 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,244,117 | $13,499,452 | $14,246,015 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $10,942,438 | $13,920,092 | $14,666,655 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,942,438 | $13,920,092 | $14,666,655 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $10,938,464 | $13,877,372 | $14,623,935 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,576,349 | $12,914,346 | $13,639,003 | $724,657 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,484,313 | $12,705,174 | $13,429,831 | $724,657 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,400,201 | $12,732,144 | $13,456,801 | $724,657 |  |

Plan 3 counts on $3,186 of Guaranteed Income Supplement, starting in 2045, when you hold $4,112,688 of savings. The supplement depends on income, not on savings, so it can change with the rules or with the order in which you draw your accounts.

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
| 15 | $1,498,370 | $895,991 | $180,294 | $422,086 | $515,247 | $199,203 | $316,045 | $0 | $692,007 | $382,655 | $309,352 | $91,069 | $0 | $3,475,682 | $520,000 | $2,955,682 |
| 16 | $1,591,952 | $951,897 | $190,895 | $449,160 | $547,530 | $212,399 | $335,132 | $0 | $734,146 | $392,826 | $341,320 | $96,533 | $0 | $3,659,466 | $503,074 | $3,156,392 |
| 17 | $1,564,444 | $933,265 | $155,609 | $475,570 | $578,740 | $224,506 | $354,234 | $0 | $765,019 | $389,928 | $375,091 | $102,325 | $0 | $3,736,368 | $493,692 | $3,242,676 |
| 18 | $1,535,320 | $912,045 | $119,741 | $503,534 | $611,728 | $237,302 | $374,425 | $0 | $762,947 | $352,665 | $410,282 | $108,465 | $0 | $3,785,355 | $454,675 | $3,330,680 |
| 19 | $1,504,482 | $888,055 | $83,286 | $533,142 | $646,596 | $250,829 | $395,768 | $0 | $805,904 | $360,527 | $445,377 | $114,973 | $0 | $3,882,230 | $457,008 | $3,425,222 |
| 20 | $1,501,477 | $870,010 | $66,977 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $851,284 | $368,836 | $482,449 | $121,871 | $0 | $4,014,193 | $459,509 | $3,554,683 |
| 21 | $1,498,296 | $849,321 | $51,293 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $899,224 | $377,616 | $521,608 | $129,183 | $0 | $4,153,646 | $462,193 | $3,691,454 |
| 22 | $1,523,951 | $836,816 | $54,309 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $949,868 | $386,895 | $562,972 | $136,934 | $0 | $4,330,039 | $465,070 | $3,864,968 |
| 23 | $1,551,115 | $823,576 | $57,502 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $1,003,368 | $396,701 | $606,666 | $145,150 | $0 | $4,516,503 | $468,157 | $4,048,346 |
| 24 | $1,579,876 | $809,557 | $60,884 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,059,885 | $407,064 | $652,821 | $153,860 | $0 | $4,713,614 | $471,467 | $4,242,147 |
| 25 | $1,610,327 | $794,715 | $64,464 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,119,590 | $418,014 | $701,576 | $163,091 | $0 | $4,921,980 | $475,017 | $4,446,963 |
| 26 | $1,642,570 | $778,999 | $68,254 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,182,662 | $429,585 | $753,077 | $172,877 | $0 | $5,142,245 | $478,824 | $4,663,420 |
| 27 | $1,676,708 | $762,359 | $72,267 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,249,292 | $441,813 | $807,479 | $183,249 | $0 | $5,375,087 | $482,908 | $4,892,179 |
| 28 | $1,712,854 | $744,741 | $76,517 | $891,596 | $1,064,898 | $413,097 | $651,801 | $0 | $1,319,680 | $454,733 | $864,947 | $0 | $194,244 | $5,621,226 | $487,288 | $5,133,938 |
| 29 | $1,721,269 | $747,348 | $81,016 | $892,905 | $1,125,598 | $436,644 | $688,954 | $0 | $1,423,845 | $498,193 | $925,652 | $0 | $195,027 | $5,870,500 | $491,985 | $5,378,516 |
| 30 | $1,727,513 | $748,917 | $85,780 | $892,816 | $1,189,757 | $461,532 | $728,224 | $0 | $1,536,071 | $544,922 | $991,149 | $0 | $195,566 | $6,133,135 | $497,022 | $5,636,113 |
| 31 | $1,731,388 | $749,367 | $90,823 | $891,198 | $1,257,573 | $487,840 | $769,733 | $0 | $1,656,872 | $595,064 | $1,061,808 | $0 | $195,836 | $6,409,860 | $502,425 | $5,907,435 |
| 32 | $1,732,701 | $748,617 | $96,164 | $887,919 | $1,329,254 | $515,646 | $813,608 | $0 | $1,786,773 | $648,749 | $1,138,024 | $0 | $195,816 | $6,701,450 | $508,220 | $6,193,230 |
| 33 | $1,731,120 | $746,446 | $101,818 | $882,855 | $1,405,022 | $545,038 | $859,984 | $0 | $1,926,427 | $706,211 | $1,220,216 | $0 | $195,485 | $7,008,693 | $514,434 | $6,494,258 |
| 34 | $1,726,553 | $742,863 | $107,805 | $875,884 | $1,485,108 | $576,105 | $909,003 | $0 | $2,076,326 | $767,495 | $1,308,832 | $0 | $194,822 | $7,332,486 | $521,100 | $6,811,386 |
| 35 | $1,718,500 | $737,663 | $114,144 | $866,692 | $1,569,759 | $608,943 | $960,816 | $0 | $2,237,316 | $832,974 | $1,404,343 | $0 | $193,770 | $7,673,663 | $528,248 | $7,145,414 |
| 36 | $1,706,858 | $730,729 | $120,856 | $855,272 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,409,927 | $902,668 | $1,507,259 | $0 | $192,333 | $8,033,233 | $535,915 | $7,497,318 |
| 37 | $1,691,256 | $721,961 | $127,962 | $841,333 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,594,954 | $976,838 | $1,618,116 | $0 | $190,458 | $8,412,177 | $544,137 | $7,868,040 |
| 38 | $1,671,315 | $711,131 | $135,486 | $824,698 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,793,208 | $1,055,725 | $1,737,484 | $0 | $188,117 | $8,811,545 | $552,956 | $8,258,589 |
| 39 | $1,646,779 | $698,118 | $143,453 | $805,209 | $1,959,445 | $760,111 | $1,199,334 | $0 | $3,005,432 | $1,139,461 | $1,865,971 | $0 | $185,286 | $9,232,480 | $562,414 | $8,670,065 |
| 40 | $1,617,191 | $682,759 | $151,888 | $782,544 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,232,574 | $1,228,353 | $2,004,221 | $0 | $181,909 | $9,676,135 | $572,558 | $9,103,577 |
| 41 | $1,582,134 | $664,802 | $160,819 | $756,513 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,475,558 | $1,322,638 | $2,152,919 | $0 | $177,957 | $10,143,753 | $583,437 | $9,560,316 |
| 42 | $1,541,278 | $644,127 | $170,275 | $726,875 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,735,228 | $1,422,433 | $2,312,795 | $0 | $173,392 | $10,636,613 | $595,105 | $10,041,508 |
| 43 | $1,494,043 | $620,488 | $180,287 | $693,268 | $2,445,868 | $948,805 | $1,497,063 | $0 | $4,012,417 | $1,527,801 | $2,484,616 | $0 | $168,155 | $11,155,757 | $607,619 | $10,548,138 |
| 44 | $1,440,008 | $593,620 | $190,888 | $655,500 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,308,141 | $1,638,955 | $2,669,187 | $0 | $162,220 | $11,702,655 | $621,040 | $11,081,615 |
| 45 | $1,378,612 | $563,286 | $202,112 | $613,213 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,623,559 | $1,756,198 | $2,867,361 | $0 | $155,532 | $12,278,796 | $635,434 | $11,643,362 |
| 46 | $1,309,286 | $529,264 | $213,997 | $566,025 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,959,872 | $1,879,827 | $3,080,045 | $0 | $148,031 | $12,885,757 | $650,872 | $12,234,885 |
| 47 | $1,231,426 | $491,263 | $226,580 | $513,583 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,318,352 | $2,010,152 | $3,308,199 | $0 | $139,668 | $13,525,215 | $667,429 | $12,857,786 |
| 48 | $1,144,422 | $448,965 | $239,903 | $455,554 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,700,085 | $2,147,242 | $3,552,843 | $0 | $130,401 | $14,198,728 | $685,186 | $13,513,541 |
| 49 | $1,047,526 | $402,003 | $254,009 | $391,514 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $6,106,341 | $2,291,294 | $3,815,047 | $0 | $120,173 | $14,907,941 | $704,231 | $14,203,710 |
| 50 | $940,048 | $350,105 | $268,945 | $320,999 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,538,566 | $2,442,627 | $4,095,939 | $0 | $108,925 | $15,654,803 | $724,657 | $14,930,146 |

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
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,250 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,442 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,642 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,850 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,067 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,292 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,527 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,771 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $7,026 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,291 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,567 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,854 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,154 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,466 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,791 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,130 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,484 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,852 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,236 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,637 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,055 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,490 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
