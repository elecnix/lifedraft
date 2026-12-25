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
- Money left in an FHSA is taxed as if it were the owner's last income. The heir or the estate really pays that tax, at a rate the document doesn't give -> what the heirs receive, and the net benefit [unknown] (#774)
- net_benefit prices the RRSP / RRIF / spousal RRSP / LIF / LIRA / FHSA balances as a deemed disposition AT THE PROJECTION HORIZON, via the same estate path as max_after_tax_estate: it treats the horizon as the date of death, so it does not model a pre-death drawdown that would spread that income over lower-bracket years -> net_benefit ranking figure (the default objective, and the console headline) [unknown] (#290)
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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,237,954 |
| Fill Registered Room No No | $9,474,668 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,237,954 | $0 | Fill Registered Room |
| No | No | $0 | $9,474,668 | $0 | Fill Registered Room |

## 5 Best Plans for Each Job Choice

| # | Job choice | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Primary promoted to director | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,237,954 | $14,991,954 | $15,716,610 | $724,657 |  |
| 2 | Primary promoted to director | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,086,094 | $14,821,307 | $15,545,964 | $724,657 |  |
| 3 | Primary promoted to director | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,076,988 | $14,804,822 | $15,529,478 | $724,657 |  |
| 4 | Primary promoted to director | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,048,122 | $14,785,890 | $15,510,547 | $724,657 |  |
| 5 | Primary promoted to director | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,980,516 | $14,708,581 | $15,433,238 | $724,657 |  |
| 11 | Stay at current jobs | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,389,403 | $13,941,966 | $14,688,529 | $746,563 |  |
| 12 | Stay at current jobs | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,310,933 | $13,876,094 | $14,622,657 | $746,563 |  |
| 13 | Stay at current jobs | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,269,742 | $13,800,368 | $14,546,931 | $746,563 |  |
| 14 | Stay at current jobs | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,267,289 | $13,825,530 | $14,572,094 | $746,563 |  |
| 15 | Stay at current jobs | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,254,848 | $13,789,883 | $14,536,446 | $746,563 |  |
| 21 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,485,543 | $13,008,099 | $13,732,755 | $724,657 |  |
| 22 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,428,998 | $12,957,212 | $13,681,869 | $724,657 |  |
| 23 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $10,378,976 | $12,878,712 | $13,603,368 | $724,657 |  |
| 24 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,319,038 | $12,837,437 | $13,562,094 | $724,657 |  |
| 25 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,286,722 | $12,796,804 | $13,521,461 | $724,657 |  |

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
| 17 | $1,564,444 | $933,265 | $155,609 | $475,570 | $578,740 | $224,506 | $354,234 | $0 | $764,881 | $394,953 | $369,929 | $102,325 | $0 | $3,736,231 | $493,692 | $3,242,539 |
| 18 | $1,535,320 | $912,045 | $119,741 | $503,534 | $611,728 | $237,302 | $374,425 | $0 | $761,891 | $379,907 | $381,984 | $108,465 | $0 | $3,784,299 | $454,675 | $3,329,624 |
| 19 | $1,504,482 | $888,055 | $83,286 | $533,142 | $646,596 | $250,829 | $395,768 | $0 | $804,788 | $387,796 | $416,992 | $114,973 | $0 | $3,881,114 | $457,008 | $3,424,106 |
| 20 | $1,501,477 | $870,010 | $66,977 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $850,106 | $396,134 | $453,972 | $121,871 | $0 | $4,013,014 | $459,509 | $3,553,505 |
| 21 | $1,498,296 | $849,321 | $51,293 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $897,979 | $404,944 | $493,035 | $129,183 | $0 | $4,152,401 | $462,193 | $3,690,209 |
| 22 | $1,523,951 | $836,816 | $54,309 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $948,553 | $414,253 | $534,300 | $136,934 | $0 | $4,328,724 | $465,070 | $3,863,653 |
| 23 | $1,551,115 | $823,576 | $57,502 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $1,001,979 | $424,089 | $577,890 | $145,150 | $0 | $4,515,114 | $468,157 | $4,046,957 |
| 24 | $1,579,876 | $809,557 | $60,884 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,058,418 | $434,482 | $623,936 | $153,860 | $0 | $4,712,147 | $471,467 | $4,240,680 |
| 25 | $1,610,327 | $794,715 | $64,464 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,118,041 | $445,463 | $672,578 | $163,091 | $0 | $4,920,431 | $475,017 | $4,445,414 |
| 26 | $1,642,570 | $778,999 | $68,254 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,181,026 | $457,065 | $723,961 | $172,877 | $0 | $5,140,608 | $478,824 | $4,661,784 |
| 27 | $1,676,708 | $762,359 | $72,267 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,247,564 | $469,323 | $778,241 | $183,249 | $0 | $5,373,359 | $482,908 | $4,890,451 |
| 28 | $1,684,863 | $765,028 | $76,517 | $843,318 | $1,064,898 | $413,097 | $651,801 | $0 | $1,338,661 | $503,032 | $835,629 | $0 | $194,244 | $5,612,215 | $487,288 | $5,124,928 |
| 29 | $1,690,884 | $766,634 | $81,016 | $843,234 | $1,125,598 | $436,644 | $688,954 | $0 | $1,444,459 | $547,252 | $897,207 | $0 | $195,027 | $5,860,729 | $491,985 | $5,368,744 |
| 30 | $1,694,579 | $767,094 | $85,780 | $841,705 | $1,189,757 | $461,532 | $728,224 | $0 | $1,558,421 | $594,768 | $963,652 | $0 | $195,566 | $6,122,550 | $497,022 | $5,625,528 |
| 31 | $1,695,760 | $766,327 | $90,823 | $838,609 | $1,257,573 | $487,840 | $769,733 | $0 | $1,681,051 | $645,711 | $1,035,340 | $0 | $195,836 | $6,398,410 | $502,425 | $5,895,985 |
| 32 | $1,694,248 | $764,258 | $96,164 | $833,826 | $1,329,254 | $515,646 | $813,608 | $0 | $1,812,864 | $700,196 | $1,112,668 | $0 | $195,816 | $6,689,089 | $508,220 | $6,180,869 |
| 33 | $1,689,879 | $760,819 | $101,818 | $827,242 | $1,405,022 | $545,038 | $859,984 | $0 | $1,954,388 | $758,328 | $1,196,060 | $0 | $195,485 | $6,995,413 | $514,434 | $6,480,978 |
| 34 | $1,682,502 | $755,950 | $107,805 | $818,747 | $1,485,108 | $576,105 | $909,003 | $0 | $2,106,156 | $820,195 | $1,285,961 | $0 | $194,822 | $7,318,265 | $521,100 | $6,797,165 |
| 35 | $1,671,982 | $749,600 | $114,144 | $808,238 | $1,569,759 | $608,943 | $960,816 | $0 | $2,268,714 | $885,870 | $1,382,845 | $0 | $193,811 | $7,658,584 | $528,248 | $7,130,336 |
| 36 | $1,658,208 | $741,729 | $120,856 | $795,623 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,442,613 | $955,407 | $1,487,205 | $0 | $192,435 | $8,017,371 | $535,915 | $7,481,456 |
| 37 | $1,641,015 | $732,235 | $127,962 | $780,819 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,628,465 | $1,028,900 | $1,599,566 | $0 | $190,682 | $8,395,672 | $544,137 | $7,851,534 |
| 38 | $1,620,343 | $721,105 | $135,486 | $763,752 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,826,833 | $1,106,358 | $1,720,475 | $0 | $188,540 | $8,794,621 | $552,956 | $8,241,665 |
| 39 | $1,596,142 | $708,413 | $143,453 | $744,275 | $1,959,445 | $760,111 | $1,199,334 | $0 | $3,038,297 | $1,187,787 | $1,850,509 | $0 | $186,003 | $9,215,423 | $562,414 | $8,653,009 |
| 40 | $1,568,338 | $694,103 | $151,888 | $722,347 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,263,494 | $1,273,223 | $1,990,271 | $0 | $183,046 | $9,659,340 | $572,558 | $9,086,782 |
| 41 | $1,537,057 | $678,208 | $160,819 | $698,029 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,502,932 | $1,362,540 | $2,140,392 | $0 | $179,671 | $10,127,763 | $583,437 | $9,544,326 |
| 42 | $1,502,210 | $660,711 | $170,275 | $671,224 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,757,291 | $1,455,765 | $2,301,527 | $0 | $175,901 | $10,622,117 | $595,105 | $10,027,012 |
| 43 | $1,463,911 | $641,682 | $180,287 | $641,942 | $2,445,868 | $948,805 | $1,497,063 | $0 | $4,027,167 | $1,552,805 | $2,474,362 | $0 | $171,725 | $11,143,945 | $607,619 | $10,536,326 |
| 44 | $1,422,164 | $621,148 | $190,888 | $610,127 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,313,253 | $1,653,641 | $2,659,612 | $0 | $167,156 | $11,694,859 | $621,040 | $11,073,818 |
| 45 | $1,377,230 | $599,284 | $202,112 | $575,834 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,616,101 | $1,758,080 | $2,858,021 | $0 | $162,196 | $12,276,620 | $635,434 | $11,641,186 |
| 46 | $1,329,204 | $576,152 | $213,997 | $539,055 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $4,936,416 | $1,866,054 | $3,070,362 | $0 | $156,867 | $12,891,054 | $650,872 | $12,240,182 |
| 47 | $1,278,440 | $551,896 | $226,580 | $499,965 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,274,759 | $1,977,322 | $3,297,437 | $0 | $151,181 | $13,540,150 | $667,429 | $12,872,721 |
| 48 | $1,225,064 | $526,564 | $239,903 | $458,597 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,631,886 | $2,091,810 | $3,540,076 | $0 | $145,188 | $14,225,957 | $685,186 | $13,540,771 |
| 49 | $1,169,381 | $500,288 | $254,009 | $415,084 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $6,008,485 | $2,209,342 | $3,799,143 | $0 | $138,909 | $14,950,676 | $704,231 | $14,246,445 |
| 50 | $1,111,604 | $473,222 | $268,945 | $369,437 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,405,356 | $2,329,823 | $4,075,533 | $0 | $132,387 | $15,716,610 | $724,657 | $14,991,954 |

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

_Generated by lifedraft scenario enumerator — 60 scenarios evaluated._
