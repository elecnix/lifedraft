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
  - year 15: RRSP contributions exceeded the deduction still useful against that year's taxable income; $201,456 was carried forward undeducted (not refunded that year)
  - largest year-end carry-forward: $204,500
- RRSP contributions already made but not yet deducted were not declared, so the deduction ledger starts empty: any carried-forward deduction on the Notice of Assessment is missing from the projection -> rrsp_tax_savings (the RRSP refund) in the early years [understates] (#286)
  - primary: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
  - spouse: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
- The RRSP refund is the bracket tax the deduction removes from the contributor's taxable income, before non-refundable credits (basic personal amount, etc.): at low income, where credits already bring the tax to zero, the modelled refund is too high -> rrsp_tax_savings (the RRSP refund) for a low-income contributor [overstates] (#286)
- Withdrawals from a LIF are taxed as the first adult's income, whoever owns the account -> retirement tax and OAS recovery, and every balance that follows from them [unknown] (#602)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,274,174 |
| Fill Registered Room No No | $9,503,149 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,274,174 | $0 | Fill Registered Room |
| No | No | $0 | $9,503,149 | $0 | Fill Registered Room |

## 5 Best Plans for Each Job Choice

| # | Job choice | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Primary promoted to director | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,274,174 | $15,009,611 | $15,734,267 | $724,657 |  |
| 2 | Primary promoted to director | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,125,898 | $14,843,307 | $15,567,964 | $724,657 |  |
| 3 | Primary promoted to director | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,104,827 | $14,813,556 | $15,538,213 | $724,657 |  |
| 4 | Primary promoted to director | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,075,614 | $14,797,122 | $15,521,779 | $724,657 |  |
| 5 | Primary promoted to director | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $12,004,262 | $14,715,789 | $15,440,445 | $724,657 |  |
| 11 | Stay at current jobs | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,399,432 | $13,954,541 | $14,701,104 | $746,563 |  |
| 12 | Stay at current jobs | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,318,463 | $13,882,373 | $14,628,936 | $746,563 |  |
| 13 | Stay at current jobs | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,271,724 | $13,828,670 | $14,575,233 | $746,563 |  |
| 14 | Stay at current jobs | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,271,115 | $13,803,846 | $14,550,409 | $746,563 |  |
| 15 | Stay at current jobs | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,265,704 | $13,803,417 | $14,549,980 | $746,563 |  |
| 21 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,632,965 | $13,213,883 | $13,938,539 | $724,657 |  |
| 22 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,601,223 | $13,192,543 | $13,917,200 | $724,657 |  |
| 23 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,569,520 | $13,135,615 | $13,860,271 | $724,657 |  |
| 24 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,551,376 | $13,126,068 | $13,850,725 | $724,657 |  |
| 25 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,538,057 | $13,124,386 | $13,849,043 | $724,657 |  |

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
| 15 | $1,498,821 | $896,442 | $180,294 | $422,086 | $531,063 | $215,324 | $315,739 | $0 | $676,753 | $373,438 | $303,315 | $91,069 | $0 | $3,476,695 | $520,000 | $2,956,695 |
| 16 | $1,592,430 | $952,375 | $190,895 | $449,160 | $564,248 | $229,440 | $334,808 | $0 | $718,032 | $383,451 | $334,581 | $96,533 | $0 | $3,660,546 | $503,074 | $3,157,472 |
| 17 | $1,566,583 | $933,770 | $157,242 | $475,570 | $596,410 | $242,518 | $353,892 | $0 | $747,994 | $385,490 | $362,504 | $102,325 | $0 | $3,739,151 | $493,692 | $3,245,460 |
| 18 | $1,537,583 | $912,580 | $121,470 | $503,534 | $630,405 | $256,341 | $374,064 | $0 | $744,042 | $370,307 | $373,735 | $108,465 | $0 | $3,787,392 | $454,675 | $3,332,717 |
| 19 | $1,506,879 | $888,622 | $85,116 | $533,142 | $666,338 | $270,953 | $395,385 | $0 | $785,933 | $378,011 | $407,921 | $114,973 | $0 | $3,884,398 | $457,008 | $3,427,390 |
| 20 | $1,504,015 | $870,610 | $68,915 | $564,490 | $704,319 | $286,397 | $417,922 | $0 | $830,187 | $386,153 | $444,034 | $121,871 | $0 | $4,016,500 | $459,509 | $3,556,991 |
| 21 | $1,500,983 | $849,956 | $53,345 | $597,682 | $744,466 | $302,722 | $441,744 | $0 | $876,937 | $394,756 | $482,181 | $129,183 | $0 | $4,156,103 | $462,193 | $3,693,910 |
| 22 | $1,526,796 | $837,489 | $56,481 | $632,826 | $786,900 | $319,977 | $466,923 | $0 | $926,324 | $403,846 | $522,478 | $136,934 | $0 | $4,332,654 | $465,070 | $3,867,583 |
| 23 | $1,554,127 | $824,288 | $59,802 | $670,036 | $831,753 | $338,215 | $493,538 | $0 | $978,496 | $413,451 | $565,045 | $145,150 | $0 | $4,519,286 | $468,157 | $4,051,129 |
| 24 | $1,583,065 | $810,312 | $63,319 | $709,434 | $879,163 | $357,494 | $521,670 | $0 | $1,033,611 | $423,600 | $610,011 | $153,860 | $0 | $4,716,576 | $471,467 | $4,245,110 |
| 25 | $1,613,705 | $795,513 | $67,042 | $751,149 | $929,276 | $377,871 | $551,405 | $0 | $1,091,834 | $434,322 | $657,512 | $163,091 | $0 | $4,925,133 | $475,017 | $4,450,116 |
| 26 | $1,646,146 | $779,845 | $70,984 | $795,317 | $982,244 | $399,409 | $582,835 | $0 | $1,153,341 | $445,652 | $707,689 | $172,877 | $0 | $5,145,600 | $478,824 | $4,666,776 |
| 27 | $1,680,494 | $763,255 | $75,158 | $842,081 | $1,038,232 | $422,176 | $616,057 | $0 | $1,218,318 | $457,622 | $760,696 | $183,249 | $0 | $5,378,658 | $482,908 | $4,895,750 |
| 28 | $1,688,669 | $765,926 | $79,577 | $843,166 | $1,097,411 | $446,240 | $651,172 | $0 | $1,307,915 | $491,177 | $816,738 | $0 | $194,244 | $5,617,789 | $487,288 | $5,130,502 |
| 29 | $1,694,707 | $767,535 | $84,256 | $842,916 | $1,159,964 | $471,675 | $688,289 | $0 | $1,412,133 | $535,231 | $876,902 | $0 | $195,027 | $5,866,592 | $491,985 | $5,374,608 |
| 30 | $1,698,412 | $767,995 | $89,211 | $841,206 | $1,226,082 | $498,561 | $727,521 | $0 | $1,524,431 | $582,571 | $941,860 | $0 | $195,566 | $6,128,719 | $497,022 | $5,631,697 |
| 31 | $1,699,598 | $767,227 | $94,456 | $837,915 | $1,295,969 | $526,979 | $768,990 | $0 | $1,645,308 | $633,323 | $1,011,984 | $0 | $195,836 | $6,404,902 | $502,425 | $5,902,477 |
| 32 | $1,698,086 | $765,156 | $100,010 | $832,920 | $1,369,839 | $557,017 | $812,822 | $0 | $1,775,274 | $687,605 | $1,087,668 | $0 | $195,816 | $6,695,920 | $508,220 | $6,187,700 |
| 33 | $1,693,710 | $761,713 | $105,891 | $826,107 | $1,447,920 | $588,767 | $859,153 | $0 | $1,914,850 | $745,519 | $1,169,331 | $0 | $195,485 | $7,002,603 | $514,434 | $6,488,168 |
| 34 | $1,686,319 | $756,838 | $112,117 | $817,364 | $1,530,451 | $622,326 | $908,125 | $0 | $2,064,566 | $807,152 | $1,257,414 | $0 | $194,822 | $7,325,834 | $521,100 | $6,804,734 |
| 35 | $1,675,778 | $750,480 | $118,710 | $806,589 | $1,617,687 | $657,799 | $959,888 | $0 | $2,224,960 | $872,576 | $1,352,384 | $0 | $193,811 | $7,666,554 | $528,248 | $7,138,305 |
| 36 | $1,661,977 | $742,600 | $125,690 | $793,687 | $1,709,895 | $695,293 | $1,014,601 | $0 | $2,396,577 | $941,845 | $1,454,732 | $0 | $192,435 | $8,025,763 | $535,915 | $7,489,848 |
| 37 | $1,644,748 | $733,095 | $133,080 | $778,573 | $1,807,359 | $734,925 | $1,072,434 | $0 | $2,580,024 | $1,015,049 | $1,564,975 | $0 | $190,682 | $8,404,510 | $544,137 | $7,860,373 |
| 38 | $1,624,033 | $721,952 | $140,906 | $761,176 | $1,910,378 | $776,816 | $1,133,562 | $0 | $2,775,855 | $1,092,199 | $1,683,656 | $0 | $188,540 | $8,803,932 | $552,956 | $8,250,976 |
| 39 | $1,599,780 | $709,245 | $149,191 | $741,344 | $2,019,270 | $821,094 | $1,198,175 | $0 | $2,984,643 | $1,173,297 | $1,811,345 | $0 | $186,003 | $9,225,232 | $562,414 | $8,662,818 |
| 40 | $1,571,917 | $694,919 | $157,963 | $719,035 | $2,134,368 | $867,897 | $1,266,472 | $0 | $3,207,016 | $1,258,378 | $1,948,639 | $0 | $183,046 | $9,669,676 | $572,558 | $9,097,118 |
| 41 | $1,540,568 | $679,005 | $167,251 | $694,312 | $2,256,027 | $917,367 | $1,338,660 | $0 | $3,443,475 | $1,347,313 | $2,096,162 | $0 | $179,671 | $10,138,658 | $583,437 | $9,555,221 |
| 42 | $1,505,646 | $661,487 | $177,086 | $667,074 | $2,384,621 | $969,657 | $1,414,964 | $0 | $3,694,691 | $1,440,130 | $2,254,561 | $0 | $175,901 | $10,633,602 | $595,105 | $10,038,497 |
| 43 | $1,467,264 | $642,436 | $187,498 | $637,330 | $2,520,544 | $1,024,927 | $1,495,617 | $0 | $3,961,247 | $1,536,730 | $2,424,517 | $0 | $171,725 | $11,156,055 | $607,619 | $10,548,436 |
| 44 | $1,425,426 | $621,878 | $198,523 | $605,025 | $2,664,215 | $1,083,348 | $1,580,867 | $0 | $4,243,829 | $1,637,095 | $2,606,735 | $0 | $167,156 | $11,707,630 | $621,040 | $11,086,590 |
| 45 | $1,380,394 | $599,988 | $210,197 | $570,209 | $2,816,075 | $1,145,099 | $1,670,977 | $0 | $4,542,978 | $1,741,027 | $2,801,951 | $0 | $162,196 | $12,290,093 | $635,434 | $11,654,658 |
| 46 | $1,332,261 | $576,828 | $222,556 | $532,877 | $2,976,592 | $1,210,370 | $1,766,222 | $0 | $4,859,386 | $1,848,458 | $3,010,928 | $0 | $156,867 | $12,905,269 | $650,872 | $12,254,397 |
| 47 | $1,281,385 | $552,544 | $235,642 | $493,199 | $3,146,258 | $1,279,361 | $1,866,897 | $0 | $5,193,601 | $1,959,142 | $3,234,459 | $0 | $151,181 | $13,555,152 | $667,429 | $12,887,722 |
| 48 | $1,227,890 | $527,182 | $249,498 | $451,210 | $3,325,594 | $1,352,284 | $1,973,310 | $0 | $5,546,367 | $2,073,001 | $3,473,365 | $0 | $145,188 | $14,241,792 | $685,186 | $13,556,606 |
| 49 | $1,172,084 | $500,876 | $264,169 | $407,040 | $3,515,153 | $1,429,364 | $2,085,789 | $0 | $5,918,358 | $2,189,860 | $3,728,498 | $0 | $138,909 | $14,967,395 | $704,231 | $14,263,164 |
| 50 | $1,114,178 | $473,778 | $279,702 | $360,698 | $3,715,517 | $1,510,838 | $2,204,679 | $0 | $6,310,359 | $2,309,616 | $4,000,742 | $0 | $132,387 | $15,734,267 | $724,657 | $15,009,611 |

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
| 15 | 25.69% | 36.12% | -10.43% | $1,090 | $3,205 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,404 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $1,341 | $3,604 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,669 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,736 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,807 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,918 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $4,035 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,193 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,360 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,537 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,724 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,922 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,131 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,319 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,514 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,716 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,927 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,147 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,376 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,615 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,864 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $7,124 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,396 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,680 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,978 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,289 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,617 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,961 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,322 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,703 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $10,105 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,528 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,976 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,450 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,952 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
