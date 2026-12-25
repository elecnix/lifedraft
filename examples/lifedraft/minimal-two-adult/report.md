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
- The CPP or QPP pension is estimated from earnings, and no earnings are declared for some past years. They count as zero, so the pension is too low if the person worked in those years -> CPP and QPP pension, and every balance that follows from it [understates] (#621)
  - primary: 1998 to 2014
  - spouse: 2000 to 2017

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,600,558 |
| Fill Registered Room No No | $8,952,139 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,600,558 | $0 | Fill Registered Room |
| No | No | $0 | $8,952,139 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,600,558 | $15,287,006 | $16,011,662 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,445,823 | $15,114,637 | $15,839,294 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,292,729 | $14,946,739 | $15,671,396 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $11,922,516 | $15,225,039 | $15,949,695 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,922,516 | $15,225,039 | $15,949,695 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $11,828,481 | $15,129,351 | $15,854,008 | $724,657 |  |
| 7 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,748,775 | $14,240,400 | $14,986,963 | $746,563 |  |
| 8 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,615,526 | $14,091,385 | $14,837,948 | $746,563 |  |
| 9 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,491,612 | $13,924,805 | $14,671,368 | $746,563 |  |
| 10 | smith_deduct_later | 80.0% | $11,113,282 | $14,225,789 | $14,972,352 | $746,563 |  |
| 11 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,113,282 | $14,225,789 | $14,972,352 | $746,563 |  |
| 12 | readvance_priority | 80.0% | $11,111,756 | $14,248,976 | $14,995,539 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,761,280 | $13,221,208 | $13,945,865 | $724,657 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,682,174 | $13,115,914 | $13,840,571 | $724,657 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,616,736 | $13,059,704 | $13,784,361 | $724,657 |  |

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
| 20 | $1,503,697 | $870,010 | $69,197 | $564,490 | $683,452 | $265,126 | $418,326 | $0 | $851,284 | $368,836 | $482,449 | $121,871 | $0 | $4,016,412 | $459,509 | $3,556,903 |
| 21 | $1,502,866 | $849,321 | $55,862 | $597,682 | $722,409 | $280,238 | $442,171 | $0 | $899,224 | $377,616 | $521,608 | $129,183 | $0 | $4,158,216 | $462,193 | $3,696,023 |
| 22 | $1,533,872 | $841,899 | $59,147 | $632,826 | $763,586 | $296,212 | $467,375 | $0 | $949,868 | $386,895 | $562,972 | $136,934 | $0 | $4,339,960 | $465,070 | $3,874,889 |
| 23 | $1,566,702 | $834,041 | $62,625 | $670,036 | $807,111 | $313,096 | $494,015 | $0 | $1,003,368 | $396,701 | $606,666 | $145,150 | $0 | $4,532,090 | $468,157 | $4,063,933 |
| 24 | $1,601,462 | $825,720 | $66,307 | $709,434 | $853,116 | $330,942 | $522,174 | $0 | $1,059,885 | $407,064 | $652,821 | $153,860 | $0 | $4,735,201 | $471,467 | $4,263,734 |
| 25 | $1,638,266 | $816,911 | $70,206 | $751,149 | $901,744 | $349,806 | $551,938 | $0 | $1,119,590 | $418,014 | $701,576 | $163,091 | $0 | $4,949,919 | $475,017 | $4,474,902 |
| 26 | $1,677,235 | $807,583 | $74,334 | $795,317 | $953,143 | $369,745 | $583,398 | $0 | $1,182,662 | $429,585 | $753,077 | $172,877 | $0 | $5,176,909 | $478,824 | $4,698,085 |
| 27 | $1,718,494 | $797,707 | $78,705 | $842,081 | $1,007,472 | $390,820 | $616,652 | $0 | $1,249,292 | $441,813 | $807,479 | $183,249 | $0 | $5,416,873 | $482,908 | $4,933,965 |
| 28 | $1,726,811 | $800,499 | $83,333 | $842,978 | $1,064,898 | $413,097 | $651,801 | $0 | $1,345,963 | $481,016 | $864,947 | $0 | $194,244 | $5,661,465 | $487,288 | $5,174,178 |
| 29 | $1,732,938 | $802,181 | $88,233 | $842,525 | $1,125,598 | $436,644 | $688,954 | $0 | $1,457,698 | $530,837 | $926,861 | $0 | $195,027 | $5,916,022 | $491,985 | $5,424,037 |
| 30 | $1,736,677 | $802,662 | $93,421 | $840,594 | $1,189,757 | $461,532 | $728,224 | $0 | $1,577,982 | $584,067 | $993,915 | $0 | $195,566 | $6,184,209 | $497,022 | $5,687,187 |
| 31 | $1,737,836 | $801,859 | $98,914 | $837,062 | $1,257,573 | $487,840 | $769,733 | $0 | $1,707,342 | $640,840 | $1,066,502 | $0 | $195,836 | $6,466,778 | $502,425 | $5,964,353 |
| 32 | $1,736,232 | $799,694 | $104,731 | $831,808 | $1,329,254 | $515,646 | $813,608 | $0 | $1,846,317 | $701,277 | $1,145,040 | $0 | $195,816 | $6,764,525 | $508,220 | $6,256,305 |
| 33 | $1,731,697 | $796,096 | $110,889 | $824,713 | $1,405,022 | $545,038 | $859,984 | $0 | $1,995,456 | $765,485 | $1,229,971 | $0 | $195,485 | $7,078,299 | $514,434 | $6,563,864 |
| 34 | $1,724,076 | $791,001 | $117,409 | $815,667 | $1,485,108 | $576,105 | $909,003 | $0 | $2,155,320 | $833,558 | $1,321,762 | $0 | $194,822 | $7,409,003 | $521,100 | $6,887,903 |
| 35 | $1,713,233 | $784,356 | $124,313 | $804,564 | $1,569,759 | $608,943 | $960,816 | $0 | $2,326,479 | $905,573 | $1,420,906 | $0 | $193,811 | $7,757,600 | $528,248 | $7,229,352 |
| 36 | $1,699,052 | $776,120 | $131,622 | $791,310 | $1,659,236 | $643,653 | $1,015,582 | $0 | $2,509,512 | $981,587 | $1,527,924 | $0 | $192,435 | $8,125,114 | $535,915 | $7,589,200 |
| 37 | $1,681,365 | $766,186 | $139,362 | $775,818 | $1,753,812 | $680,342 | $1,073,470 | $0 | $2,705,061 | $1,061,699 | $1,643,362 | $0 | $190,682 | $8,512,617 | $544,137 | $7,968,480 |
| 38 | $1,660,110 | $754,540 | $147,556 | $758,014 | $1,853,779 | $719,121 | $1,134,658 | $0 | $2,913,717 | $1,145,922 | $1,767,795 | $0 | $188,540 | $8,921,271 | $552,956 | $8,368,315 |
| 39 | $1,635,239 | $741,260 | $156,232 | $737,746 | $1,959,445 | $760,111 | $1,199,334 | $0 | $3,136,087 | $1,234,261 | $1,901,826 | $0 | $186,003 | $9,352,310 | $562,414 | $8,789,896 |
| 40 | $1,606,677 | $726,287 | $165,419 | $714,971 | $2,071,133 | $803,437 | $1,267,696 | $0 | $3,372,843 | $1,326,757 | $2,046,086 | $0 | $183,046 | $9,807,027 | $572,558 | $9,234,469 |
| 41 | $1,574,550 | $709,655 | $175,145 | $689,750 | $2,189,188 | $849,233 | $1,339,955 | $0 | $3,624,523 | $1,423,286 | $2,201,236 | $0 | $179,671 | $10,286,848 | $583,437 | $9,703,411 |
| 42 | $1,538,770 | $691,346 | $185,444 | $661,980 | $2,313,971 | $897,639 | $1,416,332 | $0 | $3,891,844 | $1,523,880 | $2,367,964 | $0 | $175,901 | $10,793,230 | $595,105 | $10,198,124 |
| 43 | $1,499,453 | $671,435 | $196,348 | $631,670 | $2,445,868 | $948,805 | $1,497,063 | $0 | $4,175,434 | $1,628,444 | $2,546,989 | $0 | $171,725 | $11,327,754 | $607,619 | $10,720,135 |
| 44 | $1,456,604 | $649,949 | $207,893 | $598,762 | $2,585,282 | $1,002,887 | $1,582,395 | $0 | $4,476,025 | $1,736,966 | $2,739,059 | $0 | $167,156 | $11,892,071 | $621,040 | $11,271,031 |
| 45 | $1,410,495 | $627,071 | $220,118 | $563,306 | $2,732,643 | $1,060,051 | $1,672,592 | $0 | $4,794,204 | $1,849,248 | $2,944,956 | $0 | $162,196 | $12,487,988 | $635,434 | $11,852,553 |
| 46 | $1,361,220 | $602,866 | $233,060 | $525,294 | $2,888,404 | $1,120,474 | $1,767,930 | $0 | $5,130,717 | $1,965,227 | $3,165,490 | $0 | $156,867 | $13,117,371 | $650,872 | $12,466,499 |
| 47 | $1,309,145 | $577,485 | $246,764 | $484,896 | $3,053,043 | $1,184,341 | $1,868,702 | $0 | $5,486,164 | $2,084,661 | $3,401,503 | $0 | $151,181 | $13,782,260 | $667,429 | $13,114,831 |
| 48 | $1,254,397 | $550,979 | $261,274 | $442,144 | $3,227,066 | $1,251,849 | $1,975,218 | $0 | $5,861,346 | $2,207,480 | $3,653,866 | $0 | $145,188 | $14,484,750 | $685,186 | $13,799,564 |
| 49 | $1,197,289 | $523,485 | $276,637 | $397,167 | $3,411,009 | $1,323,204 | $2,087,805 | $0 | $6,257,000 | $2,333,511 | $3,923,488 | $0 | $138,909 | $15,227,098 | $704,231 | $14,522,867 |
| 50 | $1,138,041 | $495,164 | $292,903 | $349,973 | $3,605,437 | $1,398,627 | $2,206,810 | $0 | $6,673,971 | $2,462,661 | $4,211,310 | $0 | $132,387 | $16,011,662 | $724,657 | $15,287,006 |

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
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,855 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,971 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,131 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,301 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,481 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,671 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,872 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,085 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,267 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,456 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,653 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,858 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,071 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,293 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,524 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,765 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $7,017 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,279 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,553 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,841 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,141 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,457 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,788 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,137 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,504 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,891 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,299 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,730 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,186 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,670 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
