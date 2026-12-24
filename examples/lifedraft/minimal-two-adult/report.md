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
  - first refused contribution in year 1
  - $16,852 of declared OWN RRSP contributions were refused (above the contributor's room)
  - $0 of declared SPOUSAL RRSP contributions were refused (the contributor's pool was exhausted)
  - $4,045 of contributions declared to the SPOUSE'S OWN RRSP were refused (above the spouse's own room)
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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $11,638,385 |
| Fill Registered Room No No | $8,047,710 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $11,638,385 | $0 | Fill Registered Room |
| No | No | $0 | $8,047,710 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,638,385 | $14,152,412 | $14,877,069 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,484,895 | $13,980,473 | $14,705,130 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,439,481 | $13,912,116 | $14,636,772 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,052,856 | $14,213,548 | $14,938,205 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,052,856 | $14,213,548 | $14,938,205 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $10,968,700 | $14,131,687 | $14,856,344 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,790,262 | $13,139,811 | $13,886,374 | $746,563 |  |
| 8 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,680,140 | $12,994,507 | $13,741,070 | $746,563 |  |
| 9 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,638,430 | $12,969,679 | $13,716,242 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $10,296,057 | $13,305,871 | $14,052,434 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,296,057 | $13,305,871 | $14,052,434 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $10,285,162 | $13,264,217 | $14,010,780 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,870,954 | $12,179,508 | $12,926,071 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,808,574 | $12,080,745 | $12,827,308 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,728,668 | $12,019,722 | $12,766,285 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $32,791 | $202,295 | $172,606 | $29,689 | $40,280 | $0 | $948,781 | $529,642 | $419,138 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $124,085 | $27,408 | $96,677 | $38,343 | $238,192 | $198,838 | $39,355 | $42,697 | $0 | $1,078,040 | $526,588 | $551,452 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $145,866 | $36,324 | $109,542 | $44,087 | $268,147 | $217,576 | $50,570 | $45,259 | $0 | $1,215,976 | $523,322 | $692,654 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $168,842 | $45,851 | $122,991 | $49,534 | $288,289 | $225,174 | $63,115 | $47,974 | $0 | $1,348,121 | $520,000 | $828,121 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $192,325 | $56,068 | $136,258 | $55,322 | $309,537 | $232,949 | $76,588 | $50,853 | $0 | $1,488,099 | $520,000 | $968,099 |
| 6 | $754,086 | $436,110 | $106,510 | $211,465 | $220,392 | $67,016 | $153,375 | $43,981 | $336,701 | $245,562 | $91,139 | $53,904 | $0 | $1,643,286 | $520,000 | $1,123,286 |
| 7 | $821,942 | $481,419 | $114,148 | $226,375 | $245,892 | $78,639 | $167,253 | $31,080 | $357,676 | $250,917 | $106,759 | $57,138 | $0 | $1,785,572 | $520,000 | $1,265,572 |
| 8 | $903,570 | $536,096 | $120,860 | $246,613 | $278,696 | $91,182 | $187,514 | $16,472 | $387,779 | $264,152 | $123,627 | $60,566 | $0 | $1,959,788 | $520,000 | $1,439,788 |
| 9 | $991,079 | $595,031 | $127,967 | $268,081 | $311,021 | $104,599 | $206,422 | $0 | $422,076 | $280,193 | $141,883 | $64,200 | $0 | $2,145,365 | $520,000 | $1,625,365 |
| 10 | $1,066,368 | $640,027 | $135,491 | $290,850 | $342,120 | $118,942 | $223,178 | $0 | $454,327 | $292,608 | $161,719 | $68,052 | $0 | $2,335,805 | $520,000 | $1,815,805 |
| 11 | $1,146,181 | $687,726 | $143,458 | $314,997 | $374,946 | $134,268 | $240,678 | $0 | $488,361 | $305,320 | $183,041 | $72,135 | $0 | $2,538,432 | $520,000 | $2,018,432 |
| 12 | $1,230,787 | $738,288 | $151,893 | $340,606 | $409,587 | $150,636 | $258,951 | $0 | $524,276 | $318,345 | $205,930 | $76,463 | $0 | $2,753,986 | $520,000 | $2,233,986 |
| 13 | $1,320,469 | $791,883 | $160,825 | $367,762 | $446,146 | $168,108 | $278,037 | $0 | $562,173 | $331,698 | $230,475 | $81,051 | $0 | $2,983,262 | $520,000 | $2,463,262 |
| 14 | $1,415,527 | $848,689 | $170,281 | $396,557 | $484,780 | $186,752 | $298,028 | $0 | $602,526 | $345,762 | $256,765 | $85,914 | $0 | $3,227,841 | $520,000 | $2,707,841 |
| 15 | $1,502,375 | $899,995 | $180,294 | $422,086 | $515,269 | $199,203 | $316,067 | $0 | $639,558 | $354,944 | $284,614 | $91,069 | $0 | $3,410,433 | $520,000 | $2,890,433 |
| 16 | $1,596,192 | $956,137 | $190,895 | $449,160 | $547,554 | $212,399 | $335,155 | $0 | $678,739 | $364,570 | $314,169 | $96,533 | $0 | $3,606,000 | $518,084 | $3,087,916 |
| 17 | $1,568,934 | $937,754 | $155,609 | $475,570 | $578,764 | $224,506 | $354,259 | $0 | $686,780 | $341,390 | $345,391 | $102,325 | $0 | $3,662,644 | $493,692 | $3,168,952 |
| 18 | $1,540,073 | $916,798 | $119,741 | $503,534 | $611,754 | $237,302 | $374,451 | $0 | $680,221 | $303,239 | $376,983 | $108,465 | $0 | $3,707,409 | $454,675 | $3,252,734 |
| 19 | $1,509,515 | $893,088 | $83,286 | $533,142 | $646,624 | $250,829 | $395,795 | $0 | $718,513 | $310,240 | $408,273 | $114,973 | $0 | $3,799,899 | $457,008 | $3,342,891 |
| 20 | $1,506,806 | $875,339 | $66,977 | $564,490 | $683,481 | $265,126 | $418,355 | $0 | $758,963 | $317,639 | $441,324 | $121,871 | $0 | $3,927,230 | $459,509 | $3,467,720 |
| 21 | $1,503,938 | $854,963 | $51,293 | $597,682 | $722,440 | $280,238 | $442,202 | $0 | $801,696 | $325,459 | $476,237 | $129,183 | $0 | $4,061,790 | $462,193 | $3,599,598 |
| 22 | $1,529,925 | $842,790 | $54,309 | $632,826 | $763,619 | $296,212 | $467,407 | $0 | $846,838 | $333,724 | $513,115 | $136,934 | $0 | $4,233,015 | $465,070 | $3,767,945 |
| 23 | $1,557,440 | $829,901 | $57,502 | $670,036 | $807,145 | $313,096 | $494,049 | $0 | $894,527 | $342,458 | $552,069 | $145,150 | $0 | $4,414,021 | $468,157 | $3,945,864 |
| 24 | $1,586,573 | $816,254 | $60,884 | $709,434 | $853,152 | $330,942 | $522,210 | $0 | $944,905 | $351,687 | $593,218 | $153,860 | $0 | $4,605,367 | $471,467 | $4,133,900 |
| 25 | $1,617,418 | $801,805 | $64,464 | $751,149 | $901,782 | $349,806 | $551,976 | $0 | $998,125 | $361,441 | $636,683 | $163,091 | $0 | $4,807,644 | $475,017 | $4,332,627 |
| 26 | $1,650,078 | $786,507 | $68,254 | $795,317 | $953,184 | $369,745 | $583,439 | $0 | $1,054,346 | $371,749 | $682,597 | $172,877 | $0 | $5,021,476 | $478,824 | $4,542,652 |
| 27 | $1,684,657 | $770,309 | $72,267 | $842,081 | $1,007,515 | $390,820 | $616,695 | $0 | $1,113,738 | $382,641 | $731,097 | $183,249 | $0 | $5,247,525 | $482,908 | $4,764,617 |
| 28 | $1,692,840 | $773,005 | $76,517 | $843,318 | $1,064,943 | $413,097 | $651,846 | $0 | $1,197,607 | $415,279 | $782,329 | $0 | $183,249 | $5,468,189 | $487,288 | $4,980,901 |
| 29 | $1,698,878 | $774,628 | $81,016 | $843,234 | $1,125,645 | $436,644 | $689,002 | $0 | $1,288,158 | $450,739 | $837,419 | $0 | $183,988 | $5,701,430 | $491,985 | $5,209,445 |
| 30 | $1,702,578 | $775,093 | $85,780 | $841,705 | $1,189,807 | $461,532 | $728,275 | $0 | $1,385,817 | $489,143 | $896,674 | $0 | $184,496 | $5,946,926 | $497,022 | $5,449,903 |
| 31 | $1,703,750 | $774,318 | $90,823 | $838,609 | $1,257,626 | $487,840 | $769,786 | $0 | $1,491,024 | $530,603 | $960,422 | $0 | $184,751 | $6,205,343 | $502,425 | $5,702,918 |
| 32 | $1,702,217 | $772,227 | $96,164 | $833,826 | $1,329,311 | $515,646 | $813,664 | $0 | $1,604,227 | $575,219 | $1,029,009 | $0 | $184,732 | $6,477,393 | $508,220 | $5,969,173 |
| 33 | $1,697,812 | $768,752 | $101,818 | $827,242 | $1,405,081 | $545,038 | $860,043 | $0 | $1,725,883 | $623,080 | $1,102,803 | $0 | $184,419 | $6,763,835 | $514,434 | $6,249,401 |
| 34 | $1,690,384 | $763,832 | $107,805 | $818,747 | $1,485,171 | $576,105 | $909,065 | $0 | $1,856,454 | $674,261 | $1,182,194 | $0 | $183,795 | $7,065,480 | $521,100 | $6,544,381 |
| 35 | $1,679,798 | $757,416 | $114,144 | $808,238 | $1,569,826 | $608,943 | $960,882 | $0 | $1,996,412 | $728,821 | $1,267,591 | $0 | $182,841 | $7,383,194 | $528,248 | $6,854,946 |
| 36 | $1,665,942 | $749,463 | $120,856 | $795,623 | $1,659,306 | $643,653 | $1,015,652 | $0 | $2,146,232 | $786,806 | $1,359,426 | $0 | $181,543 | $7,717,902 | $535,915 | $7,181,987 |
| 37 | $1,648,651 | $739,870 | $127,962 | $780,819 | $1,753,886 | $680,342 | $1,073,545 | $0 | $2,306,449 | $848,297 | $1,458,152 | $0 | $179,889 | $8,070,571 | $544,137 | $7,526,434 |
| 38 | $1,627,862 | $728,624 | $135,486 | $763,752 | $1,853,858 | $719,121 | $1,134,737 | $0 | $2,477,546 | $913,297 | $1,564,249 | $0 | $177,868 | $8,442,259 | $552,956 | $7,889,303 |
| 39 | $1,603,528 | $715,800 | $143,453 | $744,275 | $1,959,527 | $760,111 | $1,199,417 | $0 | $2,660,020 | $981,804 | $1,678,216 | $0 | $175,474 | $8,834,087 | $562,414 | $8,271,673 |
| 40 | $1,575,576 | $701,341 | $151,888 | $722,347 | $2,071,221 | $803,437 | $1,267,783 | $0 | $2,854,412 | $1,053,835 | $1,800,577 | $0 | $172,685 | $9,247,222 | $572,558 | $8,674,664 |
| 41 | $1,544,128 | $685,280 | $160,819 | $698,029 | $2,189,280 | $849,233 | $1,340,047 | $0 | $3,061,144 | $1,129,264 | $1,931,880 | $0 | $169,501 | $9,682,970 | $583,437 | $9,099,533 |
| 42 | $1,509,099 | $667,600 | $170,275 | $671,224 | $2,314,069 | $897,639 | $1,416,430 | $0 | $3,280,823 | $1,208,131 | $2,072,692 | $0 | $165,944 | $10,142,679 | $595,105 | $9,547,574 |
| 43 | $1,470,602 | $648,373 | $180,287 | $641,942 | $2,445,971 | $948,805 | $1,497,166 | $0 | $3,513,940 | $1,290,330 | $2,223,610 | $0 | $162,004 | $10,627,793 | $607,619 | $10,020,174 |
| 44 | $1,428,641 | $627,625 | $190,888 | $610,127 | $2,585,391 | $1,002,887 | $1,582,505 | $0 | $3,761,098 | $1,375,846 | $2,385,252 | $0 | $157,695 | $11,139,828 | $621,040 | $10,518,788 |
| 45 | $1,383,479 | $605,533 | $202,112 | $575,834 | $2,732,759 | $1,060,051 | $1,672,707 | $0 | $4,022,741 | $1,464,479 | $2,558,262 | $0 | $153,015 | $11,680,443 | $635,434 | $11,045,009 |
| 46 | $1,335,211 | $582,159 | $213,997 | $539,055 | $2,888,526 | $1,120,474 | $1,768,052 | $0 | $4,299,476 | $1,556,168 | $2,743,308 | $0 | $147,988 | $12,251,365 | $650,872 | $11,600,493 |
| 47 | $1,284,195 | $557,650 | $226,580 | $499,965 | $3,053,172 | $1,184,341 | $1,868,831 | $0 | $4,591,753 | $1,650,669 | $2,941,084 | $0 | $142,623 | $12,854,471 | $667,429 | $12,187,041 |
| 48 | $1,230,554 | $532,054 | $239,903 | $458,597 | $3,227,203 | $1,251,849 | $1,975,354 | $0 | $4,900,237 | $1,747,933 | $3,152,305 | $0 | $136,970 | $13,491,717 | $685,186 | $12,806,531 |
| 49 | $1,174,598 | $505,505 | $254,009 | $415,084 | $3,411,153 | $1,323,204 | $2,087,949 | $0 | $5,225,498 | $1,847,782 | $3,377,716 | $0 | $131,047 | $14,165,186 | $704,231 | $13,460,955 |
| 50 | $1,116,539 | $478,157 | $268,945 | $369,437 | $3,605,589 | $1,398,627 | $2,206,962 | $0 | $5,568,221 | $1,950,133 | $3,618,089 | $0 | $124,893 | $14,877,069 | $724,657 | $14,152,412 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $230 | $1,046 | $2,848 | $0 | 48.07% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $17,811 | $933 | $486 | $2,140 | $3,279 | $0 | 47.82% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $1,045 | $763 | $3,285 | $3,770 | $0 | 48.97% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,165 | $1,072 | $4,482 | $4,322 | $0 | 50.40% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,296 | $1,405 | $5,734 | $4,919 | $0 | 51.61% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $14,093 | $1,434 | $1,744 | $7,043 | $5,579 | $0 | 52.91% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $10,193 | $1,583 | $2,119 | $8,413 | $6,360 | $0 | 54.92% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $13,613 | $1,762 | $2,538 | $9,846 | $7,174 | $0 | 56.39% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $13,754 | $1,958 | $2,991 | $11,344 | $8,042 | $0 | 57.68% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $2,161 | $3,472 | $12,912 | $8,966 | $0 | 58.82% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $2,344 | $3,856 | $14,551 | $9,946 | $0 | 59.86% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $2,539 | $4,231 | $16,266 | $10,985 | $0 | 60.81% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $2,745 | $4,606 | $18,059 | $12,086 | $0 | 61.68% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $2,962 | $4,919 | $19,935 | $13,252 | $0 | 62.50% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $3,165 | $0 | $21,897 | $14,602 | $0 | 63.80% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,361 | $0 | $23,026 | $15,290 | $0 | 64.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,558 | $0 | $23,026 | $15,113 | $0 | 64.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,619 | $0 | $23,026 | $14,929 | $0 | 64.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,683 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,751 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,859 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,972 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,127 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,290 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,463 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,646 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,840 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,044 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,226 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,416 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,613 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,817 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,031 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,253 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,484 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,725 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,977 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,240 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,515 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,803 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,104 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,421 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,753 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,103 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,471 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,858 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,268 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,701 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,158 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,643 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |

## Runway — Months to Insolvency After the Income Shock

The headline is a *labelled interpolation* inside an honest bracket (the engine steps in years; ~N mo is a point estimate, [lo–hi] the range). `>=N mo (survives)` = the cushion outlasts the horizon.

| Scenario | Runway | Stress begins | Caveats |
| --- | --- | --- | --- |
| Primary promoted to director | >=160 mo (survives working life) | ~4 mo | — |
| Stay at current jobs | n/a (no shock) | — | — |
| Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | >=160 mo (survives working life) | ~4 mo | — |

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
