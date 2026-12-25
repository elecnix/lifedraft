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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,264,827 |
| Fill Registered Room No No | $9,502,060 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,264,827 | $0 | Fill Registered Room |
| No | No | $0 | $9,502,060 | $0 | Fill Registered Room |

## 5 Best Plans for Each Job Choice

| # | Job choice | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Primary promoted to director | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,264,827 | $14,997,878 | $15,722,534 | $724,657 |  |
| 2 | Primary promoted to director | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,112,965 | $14,827,228 | $15,551,885 | $724,657 |  |
| 3 | Primary promoted to director | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,103,710 | $14,810,379 | $15,535,035 | $724,657 |  |
| 4 | Primary promoted to director | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,070,765 | $14,791,040 | $15,515,697 | $724,657 |  |
| 5 | Primary promoted to director | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $12,003,105 | $14,713,600 | $15,438,257 | $724,657 |  |
| 11 | Stay at current jobs | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,389,403 | $13,941,966 | $14,688,529 | $746,563 |  |
| 12 | Stay at current jobs | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,314,001 | $13,876,800 | $14,623,363 | $746,563 |  |
| 13 | Stay at current jobs | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,270,353 | $13,826,226 | $14,572,789 | $746,563 |  |
| 14 | Stay at current jobs | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,269,742 | $13,800,368 | $14,546,931 | $746,563 |  |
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
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $127,524 | $30,847 | $96,677 | $36,449 | $262,048 | $220,292 | $41,756 | $42,697 | $0 | $1,114,899 | $526,588 | $588,311 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $152,654 | $43,113 | $109,542 | $42,080 | $290,121 | $236,052 | $54,069 | $45,259 | $0 | $1,254,534 | $523,322 | $731,212 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $176,018 | $54,613 | $121,406 | $47,406 | $311,436 | $243,811 | $67,625 | $47,974 | $0 | $1,388,472 | $520,000 | $868,472 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $199,910 | $65,329 | $134,582 | $53,067 | $333,919 | $251,757 | $82,162 | $50,853 | $0 | $1,530,331 | $520,000 | $1,010,331 |
| 6 | $753,488 | $435,512 | $106,510 | $211,465 | $229,995 | $76,805 | $153,189 | $42,188 | $360,552 | $262,718 | $97,835 | $53,904 | $0 | $1,687,246 | $520,000 | $1,167,246 |
| 7 | $820,676 | $480,153 | $114,148 | $226,375 | $255,782 | $88,986 | $166,796 | $29,813 | $382,800 | $268,248 | $114,552 | $57,138 | $0 | $1,831,335 | $520,000 | $1,311,335 |
| 8 | $901,557 | $534,084 | $120,860 | $246,613 | $289,411 | $102,119 | $187,292 | $15,801 | $413,747 | $281,171 | $132,576 | $60,566 | $0 | $2,007,468 | $520,000 | $1,487,468 |
| 9 | $988,236 | $592,189 | $127,967 | $268,081 | $322,346 | $116,159 | $206,187 | $0 | $449,179 | $297,153 | $152,026 | $64,200 | $0 | $2,195,042 | $520,000 | $1,675,042 |
| 10 | $1,063,358 | $637,018 | $135,491 | $290,850 | $354,091 | $131,161 | $222,930 | $0 | $482,882 | $309,773 | $173,109 | $68,052 | $0 | $2,387,836 | $520,000 | $1,867,836 |
| 11 | $1,142,995 | $684,540 | $143,458 | $314,997 | $387,598 | $147,184 | $240,415 | $0 | $518,447 | $322,703 | $195,744 | $72,135 | $0 | $2,592,934 | $520,000 | $2,072,934 |
| 12 | $1,227,413 | $734,914 | $151,893 | $340,606 | $422,961 | $164,288 | $258,673 | $0 | $555,974 | $335,956 | $220,018 | $76,463 | $0 | $2,811,084 | $520,000 | $2,291,084 |
| 13 | $1,316,897 | $788,311 | $160,825 | $367,762 | $460,282 | $182,538 | $277,743 | $0 | $595,570 | $349,550 | $246,020 | $81,051 | $0 | $3,043,084 | $520,000 | $2,523,084 |
| 14 | $1,411,745 | $844,907 | $170,281 | $396,557 | $499,722 | $202,005 | $297,717 | $0 | $637,736 | $363,889 | $273,847 | $85,914 | $0 | $3,290,547 | $520,000 | $2,770,547 |
| 15 | $1,498,370 | $895,991 | $180,294 | $422,086 | $531,063 | $215,324 | $315,739 | $0 | $676,753 | $373,438 | $303,315 | $91,069 | $0 | $3,476,244 | $520,000 | $2,956,244 |
| 16 | $1,591,952 | $951,897 | $190,895 | $449,160 | $564,248 | $229,440 | $334,808 | $0 | $718,032 | $383,451 | $334,581 | $96,533 | $0 | $3,660,068 | $503,074 | $3,156,994 |
| 17 | $1,564,444 | $933,265 | $155,609 | $475,570 | $596,410 | $242,518 | $353,892 | $0 | $747,856 | $385,419 | $362,437 | $102,325 | $0 | $3,736,875 | $493,692 | $3,243,183 |
| 18 | $1,535,320 | $912,045 | $119,741 | $503,534 | $630,405 | $256,341 | $374,064 | $0 | $743,897 | $370,235 | $373,662 | $108,465 | $0 | $3,784,982 | $454,675 | $3,330,307 |
| 19 | $1,504,482 | $888,055 | $83,286 | $533,142 | $666,338 | $270,953 | $395,385 | $0 | $785,779 | $377,937 | $407,842 | $114,973 | $0 | $3,881,847 | $457,008 | $3,424,839 |
| 20 | $1,501,477 | $870,010 | $66,977 | $564,490 | $704,319 | $286,397 | $417,922 | $0 | $830,024 | $386,077 | $443,947 | $121,871 | $0 | $4,013,800 | $459,509 | $3,554,290 |
| 21 | $1,498,296 | $849,321 | $51,293 | $597,682 | $744,466 | $302,722 | $441,744 | $0 | $876,765 | $394,678 | $482,087 | $129,183 | $0 | $4,153,244 | $462,193 | $3,691,051 |
| 22 | $1,523,951 | $836,816 | $54,309 | $632,826 | $786,900 | $319,977 | $466,923 | $0 | $926,142 | $403,767 | $522,376 | $136,934 | $0 | $4,329,627 | $465,070 | $3,864,556 |
| 23 | $1,551,115 | $823,576 | $57,502 | $670,036 | $831,753 | $338,215 | $493,538 | $0 | $978,304 | $413,370 | $564,934 | $145,150 | $0 | $4,516,082 | $468,157 | $4,047,925 |
| 24 | $1,579,876 | $809,557 | $60,884 | $709,434 | $879,163 | $357,494 | $521,670 | $0 | $1,033,408 | $423,517 | $609,892 | $153,860 | $0 | $4,713,184 | $471,467 | $4,241,717 |
| 25 | $1,610,327 | $794,715 | $64,464 | $751,149 | $929,276 | $377,871 | $551,405 | $0 | $1,091,620 | $434,237 | $657,383 | $163,091 | $0 | $4,921,542 | $475,017 | $4,446,525 |
| 26 | $1,642,570 | $778,999 | $68,254 | $795,317 | $982,244 | $399,409 | $582,835 | $0 | $1,153,115 | $445,565 | $707,551 | $172,877 | $0 | $5,141,799 | $478,824 | $4,662,974 |
| 27 | $1,676,708 | $762,359 | $72,267 | $842,081 | $1,038,232 | $422,176 | $616,057 | $0 | $1,218,079 | $457,532 | $760,547 | $183,249 | $0 | $5,374,633 | $482,908 | $4,891,726 |
| 28 | $1,684,863 | $765,028 | $76,517 | $843,318 | $1,097,411 | $446,240 | $651,172 | $0 | $1,307,513 | $490,935 | $816,578 | $0 | $194,244 | $5,613,580 | $487,288 | $5,126,293 |
| 29 | $1,690,884 | $766,634 | $81,016 | $843,234 | $1,159,964 | $471,675 | $688,289 | $0 | $1,411,554 | $534,830 | $876,724 | $0 | $195,027 | $5,862,190 | $491,985 | $5,370,206 |
| 30 | $1,694,579 | $767,094 | $85,780 | $841,705 | $1,226,082 | $498,561 | $727,521 | $0 | $1,523,660 | $582,005 | $941,655 | $0 | $195,566 | $6,124,115 | $497,022 | $5,627,092 |
| 31 | $1,695,760 | $766,327 | $90,823 | $838,609 | $1,295,969 | $526,979 | $768,990 | $0 | $1,644,329 | $632,586 | $1,011,744 | $0 | $195,836 | $6,400,085 | $502,425 | $5,897,660 |
| 32 | $1,694,248 | $764,258 | $96,164 | $833,826 | $1,369,839 | $557,017 | $812,822 | $0 | $1,774,072 | $686,689 | $1,087,383 | $0 | $195,816 | $6,690,880 | $508,220 | $6,182,661 |
| 33 | $1,689,879 | $760,819 | $101,818 | $827,242 | $1,447,920 | $588,767 | $859,153 | $0 | $1,913,407 | $744,417 | $1,168,990 | $0 | $195,485 | $6,997,330 | $514,434 | $6,482,895 |
| 34 | $1,682,502 | $755,950 | $107,805 | $818,747 | $1,530,451 | $622,326 | $908,125 | $0 | $2,062,864 | $805,858 | $1,257,007 | $0 | $194,822 | $7,320,315 | $521,100 | $6,799,216 |
| 35 | $1,671,982 | $749,600 | $114,144 | $808,238 | $1,617,687 | $657,799 | $959,888 | $0 | $2,222,980 | $871,082 | $1,351,898 | $0 | $193,811 | $7,660,778 | $528,248 | $7,132,529 |
| 36 | $1,658,208 | $741,729 | $120,856 | $795,623 | $1,709,895 | $695,293 | $1,014,601 | $0 | $2,394,299 | $940,144 | $1,454,156 | $0 | $192,435 | $8,019,717 | $535,915 | $7,483,802 |
| 37 | $1,641,015 | $732,235 | $127,962 | $780,819 | $1,807,359 | $734,925 | $1,072,434 | $0 | $2,577,427 | $1,013,133 | $1,564,293 | $0 | $190,682 | $8,398,180 | $544,137 | $7,854,043 |
| 38 | $1,620,343 | $721,105 | $135,486 | $763,752 | $1,910,378 | $776,816 | $1,133,562 | $0 | $2,772,916 | $1,090,061 | $1,682,855 | $0 | $188,540 | $8,797,303 | $552,956 | $8,244,347 |
| 39 | $1,596,142 | $708,413 | $143,453 | $744,275 | $2,019,270 | $821,094 | $1,198,175 | $0 | $2,981,338 | $1,170,929 | $1,810,409 | $0 | $186,003 | $9,218,290 | $562,414 | $8,655,876 |
| 40 | $1,568,338 | $694,103 | $151,888 | $722,347 | $2,134,368 | $867,897 | $1,266,472 | $0 | $3,203,323 | $1,255,772 | $1,947,551 | $0 | $183,046 | $9,662,404 | $572,558 | $9,089,846 |
| 41 | $1,537,057 | $678,208 | $160,819 | $698,029 | $2,256,027 | $917,367 | $1,338,660 | $0 | $3,439,367 | $1,344,463 | $2,094,904 | $0 | $179,671 | $10,131,038 | $583,437 | $9,547,601 |
| 42 | $1,502,210 | $660,711 | $170,275 | $671,224 | $2,384,621 | $969,657 | $1,414,964 | $0 | $3,690,141 | $1,437,027 | $2,253,114 | $0 | $175,901 | $10,625,616 | $595,105 | $10,030,511 |
| 43 | $1,463,911 | $641,682 | $180,287 | $641,942 | $2,520,544 | $1,024,927 | $1,495,617 | $0 | $3,956,229 | $1,533,368 | $2,422,861 | $0 | $171,725 | $11,147,684 | $607,619 | $10,540,065 |
| 44 | $1,422,164 | $621,148 | $190,888 | $610,127 | $2,664,215 | $1,083,348 | $1,580,867 | $0 | $4,238,314 | $1,633,466 | $2,604,847 | $0 | $167,156 | $11,698,853 | $621,040 | $11,077,813 |
| 45 | $1,377,230 | $599,284 | $202,112 | $575,834 | $2,816,075 | $1,145,099 | $1,670,977 | $0 | $4,536,936 | $1,737,126 | $2,799,810 | $0 | $162,196 | $12,280,887 | $635,434 | $11,645,453 |
| 46 | $1,329,204 | $576,152 | $213,997 | $539,055 | $2,976,592 | $1,210,370 | $1,766,222 | $0 | $4,852,785 | $1,844,277 | $3,008,509 | $0 | $156,867 | $12,895,612 | $650,872 | $12,244,739 |
| 47 | $1,278,440 | $551,896 | $226,580 | $499,965 | $3,146,258 | $1,279,361 | $1,866,897 | $0 | $5,186,412 | $1,954,675 | $3,231,737 | $0 | $151,181 | $13,545,017 | $667,429 | $12,877,588 |
| 48 | $1,225,064 | $526,564 | $239,903 | $458,597 | $3,325,594 | $1,352,284 | $1,973,310 | $0 | $5,538,555 | $2,068,243 | $3,470,312 | $0 | $145,188 | $14,231,154 | $685,186 | $13,545,967 |
| 49 | $1,169,381 | $500,288 | $254,009 | $415,084 | $3,515,153 | $1,429,364 | $2,085,789 | $0 | $5,909,890 | $2,184,804 | $3,725,085 | $0 | $138,909 | $14,956,225 | $704,231 | $14,251,994 |
| 50 | $1,111,604 | $473,222 | $268,945 | $369,437 | $3,715,517 | $1,510,838 | $2,204,679 | $0 | $6,301,200 | $2,304,259 | $3,996,940 | $0 | $132,387 | $15,722,534 | $724,657 | $14,997,878 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $264 | $1,046 | $2,922 | $0 | 55.18% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $17,811 | $933 | $541 | $2,140 | $3,396 | $0 | 53.28% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $1,056 | $833 | $3,285 | $3,916 | $0 | 53.43% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,185 | $1,153 | $4,482 | $4,491 | $0 | 54.18% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,318 | $1,493 | $5,734 | $5,106 | $0 | 54.86% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $13,848 | $1,456 | $1,835 | $7,043 | $5,777 | $0 | 55.72% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $9,932 | $1,611 | $2,215 | $8,413 | $6,570 | $0 | 57.41% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $13,371 | $1,790 | $2,636 | $9,846 | $7,389 | $0 | 58.57% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $13,497 | $1,988 | $3,091 | $11,344 | $8,260 | $0 | 59.60% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $2,191 | $3,573 | $12,912 | $9,186 | $0 | 60.54% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $2,377 | $3,948 | $14,551 | $10,169 | $0 | 61.39% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $2,573 | $4,324 | $16,266 | $11,210 | $0 | 62.19% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $2,781 | $4,689 | $18,059 | $12,313 | $0 | 62.94% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $3,000 | $5,002 | $19,935 | $13,480 | $0 | 63.64% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $3,205 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,404 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,603 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,667 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,734 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,804 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,915 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $4,031 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,189 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,357 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,533 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,720 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,918 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,127 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,314 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,509 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,712 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,923 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,143 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,372 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,610 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,859 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $7,120 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,391 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,676 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,973 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,285 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,613 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,957 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,318 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,699 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $10,101 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,525 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,973 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,447 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,949 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
