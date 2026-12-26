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
Spending, public pensions and other yearly amounts are in dollars of 2026-07-12, the document's date, and grow with inflation, 2% a year. Salaries grow by 2% a year instead. Contract payments, such as a mortgage or insurance premiums, stay the same. A salary or an employer pension that starts later is in dollars of the day it starts. A one-time amount with its own date is in dollars of that date, but a yearly expense or tuition that starts later is in dollars of the document's date. Each balance, estate and net benefit is in dollars of the year it is counted in, so the last year's buy less than today's.
Known approximations affecting this run's headline figures:
- Money left in an FHSA is taxed as if it were the owner's last income. The heir or the estate really pays that tax, at a rate the document doesn't give -> what the heirs receive, and the net benefit [unknown] (#774)
- net_benefit prices the RRSP / RRIF / spousal RRSP / LIF / LIRA / FHSA balances as a deemed disposition AT THE PROJECTION HORIZON, via the same estate path as max_after_tax_estate: it treats the horizon as the date of death, so it does not model a pre-death drawdown that would spread that income over lower-bracket years -> net_benefit ranking figure (the default objective, and the console headline) [unknown] (#290)
- net_benefit prices the registered balances (issue #290) and the SM sleeve (issue #1034) via the estate code path, so the spousal-rollover election MOVES it; but it still prices the non-reg pot with its own marginal_rate (not the estate's progressive stacking + rollover), and it does not price TFSA / principal-residence / life-insurance at death at all -- so those estate elections remain inert; rank on max_after_tax_estate to see the FULL estate priced -> net_benefit ranking figure (the default objective, and the console headline) -- its partial blindness to the /estate election levers specifically [unknown] (#672)
- #1034 closed the SM sleeve's UNTAXED terminal gain but left a residual pro-leverage bias: net_benefit prices the SM sleeve's deemed disposition via the estate path (split across two terminal returns, progressive terminal-YEAR indexed brackets) but the non-reg pot via its own flat marginal_rate on ONE household return against START-year brackets -- so an IDENTICAL dollar of accrued gain is worth roughly 5% more inside the SM sleeve than outside it (measured: a $700k/$500k pot scores ~$674k as the sleeve vs ~$664k as non-reg, a ~$10k gap on a $200k gain). The two pots use different bases, not one; the inconsistency is not conservatively biased -- it favours leverage -> net_benefit ranking figure (the default objective) -- the residual cross-pot basis inconsistency that still tilts it toward leverage [unknown] (#1034)
- Some RRSP contributions were deducted after the year they were made, or never, because they exceeded the deduction that could still reduce that year's tax or the plan delayed them past the projection's end. A later claim uses a PROJECTED income and rate -- not refunded in the contribution year -> rrsp_tax_savings (the RRSP refund) in the years after the carry, and any ranking that sums it [unknown] (#286)
  - year 14: more RRSP deductions were waiting than that year's taxable income could use; $86,433 was carried forward undeducted (not refunded that year)
  - largest year-end carry-forward: $92,460
- RRSP contributions already made but not yet deducted were not declared, so the deduction ledger starts empty: any carried-forward deduction on the Notice of Assessment is missing from the projection -> rrsp_tax_savings (the RRSP refund) in the early years [understates] (#286)
  - primary: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
  - spouse: RRSP room is declared but undeducted contributions are not -- the deduction ledger started empty. Declare room.rrsp.undeducted_contributions (Notice of Assessment > RRSP deduction limit statement > unused RRSP contributions available to deduct); 0 is a valid answer
- The RRSP refund is the bracket tax the deduction removes from the contributor's taxable income, before non-refundable credits (basic personal amount, etc.): at low income, where credits already bring the tax to zero, the modelled refund is too high -> rrsp_tax_savings (the RRSP refund) for a low-income contributor [overstates] (#286)
- Withdrawals from a LIF are taxed as the first adult's income, whoever owns the account -> retirement tax and OAS recovery, and every balance that follows from them [unknown] (#602)

## Best Per Category

| Category | Net Benefit |
| --- | --- |
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $8,587,786 |
| Fill Registered Room No No | $5,825,974 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $8,587,786 | $0 | Fill Registered Room |
| No | No | $0 | $5,825,974 | $0 | Fill Registered Room |

## 5 Best Plans for Each Job Choice

| # | Job choice | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Primary promoted to director | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $8,587,786 | $10,625,525 | $11,350,181 | $724,657 |  |
| 2 | Primary promoted to director | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $8,446,047 | $10,499,334 | $11,223,991 | $724,657 |  |
| 3 | Primary promoted to director | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $8,380,728 | $10,305,624 | $11,030,280 | $724,657 |  |
| 4 | Primary promoted to director | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $8,133,651 | $10,170,690 | $10,895,346 | $724,657 |  |
| 5 | Primary promoted to director | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $8,079,787 | $9,521,491 | $10,246,148 | $724,657 |  |
| 11 | Stay at current jobs | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $7,338,820 | $9,207,173 | $9,953,736 | $746,563 |  |
| 12 | Stay at current jobs | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $7,293,685 | $9,167,570 | $9,914,133 | $746,563 |  |
| 13 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $7,097,583 | $8,973,108 | $9,697,764 | $724,657 |  |
| 14 | Stay at current jobs | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $7,074,730 | $8,885,165 | $9,631,728 | $746,563 |  |
| 15 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $7,047,098 | $8,927,686 | $9,652,343 | $724,657 |  |
| 16 | Stay at current jobs | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $7,011,976 | $8,913,515 | $9,660,078 | $746,563 |  |
| 17 | Stay at current jobs | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $6,835,411 | $8,086,953 | $8,833,516 | $746,563 |  |
| 21 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $6,809,062 | $8,658,667 | $9,383,323 | $724,657 |  |
| 22 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $6,759,150 | $8,690,719 | $9,415,375 | $724,657 |  |
| 25 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $6,633,706 | $7,923,778 | $8,648,435 | $724,657 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Non-registered-first (realize taxable investments first)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,005 | $228,207 | $197,309 | $30,898 | $40,280 | $0 | $969,468 | $529,642 | $439,825 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $127,524 | $30,847 | $96,677 | $36,449 | $261,085 | $219,329 | $41,756 | $42,697 | $0 | $1,112,096 | $526,588 | $585,508 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $154,494 | $44,953 | $109,542 | $42,080 | $285,323 | $231,298 | $54,025 | $45,259 | $0 | $1,245,964 | $523,322 | $722,641 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $181,195 | $60,274 | $120,920 | $47,406 | $306,382 | $239,022 | $67,360 | $47,974 | $0 | $1,382,814 | $520,000 | $862,814 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $205,382 | $71,313 | $134,069 | $53,067 | $328,595 | $246,930 | $81,665 | $50,853 | $0 | $1,524,525 | $520,000 | $1,004,525 |
| 6 | $753,488 | $435,512 | $106,510 | $211,465 | $234,936 | $83,131 | $151,805 | $42,188 | $353,270 | $256,178 | $97,092 | $53,904 | $0 | $1,678,772 | $520,000 | $1,158,772 |
| 7 | $820,676 | $480,153 | $114,148 | $226,375 | $260,013 | $95,672 | $164,341 | $29,813 | $375,129 | $261,655 | $113,474 | $57,138 | $0 | $1,821,579 | $520,000 | $1,301,579 |
| 8 | $901,557 | $534,084 | $120,860 | $246,613 | $290,664 | $109,186 | $181,478 | $15,801 | $404,756 | $273,611 | $131,146 | $60,566 | $0 | $1,993,225 | $520,000 | $1,473,225 |
| 9 | $988,236 | $592,189 | $127,967 | $268,081 | $321,883 | $123,629 | $198,254 | $0 | $436,025 | $285,842 | $150,183 | $64,200 | $0 | $2,174,723 | $520,000 | $1,654,723 |
| 10 | $1,063,358 | $637,018 | $135,491 | $290,850 | $353,678 | $139,057 | $214,621 | $0 | $469,023 | $298,363 | $170,660 | $68,052 | $0 | $2,366,662 | $520,000 | $1,846,662 |
| 11 | $1,142,995 | $684,540 | $143,458 | $314,997 | $386,059 | $155,529 | $230,530 | $0 | $503,845 | $311,187 | $192,658 | $72,135 | $0 | $2,569,683 | $520,000 | $2,049,683 |
| 12 | $1,227,413 | $734,914 | $151,893 | $340,606 | $419,034 | $171,995 | $247,039 | $0 | $540,589 | $324,330 | $216,260 | $76,463 | $0 | $2,784,450 | $520,000 | $2,264,450 |
| 13 | $1,316,897 | $788,311 | $160,825 | $367,762 | $452,612 | $188,103 | $264,509 | $0 | $579,361 | $337,806 | $241,555 | $81,051 | $0 | $3,011,663 | $520,000 | $2,491,663 |
| 14 | $1,411,745 | $844,907 | $170,281 | $396,557 | $509,343 | $211,583 | $297,760 | $0 | $620,647 | $352,012 | $268,635 | $85,914 | $0 | $3,275,310 | $520,000 | $2,755,310 |
| 15 | $1,500,126 | $897,747 | $180,294 | $422,086 | $541,232 | $225,448 | $315,784 | $0 | $627,606 | $344,323 | $283,283 | $91,069 | $0 | $3,431,020 | $520,000 | $2,911,020 |
| 16 | $1,593,811 | $953,756 | $190,895 | $449,160 | $574,996 | $240,141 | $334,856 | $0 | $634,321 | $336,938 | $297,383 | $96,533 | $0 | $3,586,644 | $509,463 | $3,077,181 |
| 17 | $1,687,527 | $1,009,837 | $202,120 | $475,570 | $607,771 | $253,829 | $353,942 | $0 | $517,896 | $265,508 | $252,388 | $102,325 | $0 | $3,641,359 | $493,692 | $3,147,668 |
| 18 | $1,786,754 | $1,069,216 | $214,004 | $503,534 | $642,414 | $268,297 | $374,117 | $0 | $367,142 | $181,787 | $185,355 | $108,465 | $0 | $3,671,671 | $454,675 | $3,216,996 |
| 19 | $1,891,815 | $1,132,086 | $226,588 | $533,142 | $679,032 | $283,590 | $395,442 | $0 | $250,005 | $119,641 | $130,364 | $114,973 | $0 | $3,746,099 | $457,008 | $3,289,091 |
| 20 | $2,003,054 | $1,198,652 | $239,911 | $564,490 | $717,736 | $299,755 | $417,982 | $0 | $157,673 | $72,979 | $84,694 | $121,871 | $0 | $3,856,442 | $459,509 | $3,396,932 |
| 21 | $2,120,833 | $1,269,133 | $254,018 | $597,682 | $758,647 | $316,841 | $441,807 | $0 | $57,783 | $25,886 | $31,897 | $129,183 | $0 | $3,970,980 | $462,193 | $3,508,788 |
| 22 | $2,227,065 | $1,325,285 | $268,954 | $632,826 | $801,820 | $334,830 | $466,990 | $0 | $0 | $0 | $0 | $136,934 | $0 | $4,121,519 | $465,070 | $3,656,448 |
| 23 | $2,259,129 | $1,304,324 | $284,769 | $670,036 | $847,454 | $353,846 | $493,608 | $0 | $0 | $0 | $0 | $145,150 | $0 | $4,261,492 | $468,157 | $3,793,335 |
| 24 | $2,291,051 | $1,280,103 | $301,513 | $709,434 | $895,689 | $373,945 | $521,744 | $0 | $0 | $0 | $0 | $153,860 | $0 | $4,407,477 | $471,467 | $3,936,010 |
| 25 | $2,322,782 | $1,252,391 | $319,242 | $751,149 | $946,673 | $395,190 | $551,483 | $0 | $0 | $0 | $0 | $163,091 | $0 | $4,559,775 | $475,017 | $4,084,758 |
| 26 | $2,354,271 | $1,220,941 | $338,013 | $795,317 | $1,000,564 | $417,646 | $582,918 | $0 | $0 | $0 | $0 | $172,877 | $0 | $4,718,704 | $478,824 | $4,239,879 |
| 27 | $2,385,460 | $1,185,490 | $357,889 | $842,081 | $1,057,526 | $441,381 | $616,144 | $0 | $0 | $0 | $0 | $183,249 | $0 | $4,884,600 | $482,908 | $4,401,692 |
| 28 | $2,396,809 | $1,189,639 | $378,933 | $828,237 | $1,117,805 | $466,540 | $651,264 | $0 | $16,523 | $16,523 | $0 | $0 | $194,244 | $5,054,931 | $487,288 | $4,567,643 |
| 29 | $2,405,102 | $1,192,138 | $401,214 | $811,751 | $1,181,520 | $493,133 | $688,387 | $0 | $42,783 | $42,023 | $760 | $0 | $195,027 | $5,229,193 | $491,985 | $4,737,208 |
| 30 | $2,410,063 | $1,192,853 | $424,805 | $792,405 | $1,248,866 | $521,242 | $727,625 | $0 | $71,951 | $69,223 | $2,728 | $0 | $195,566 | $5,410,673 | $497,022 | $4,913,651 |
| 31 | $2,411,426 | $1,191,660 | $449,784 | $769,982 | $1,320,051 | $550,952 | $769,099 | $0 | $104,216 | $98,179 | $6,038 | $0 | $195,836 | $5,599,721 | $502,425 | $5,097,296 |
| 32 | $2,408,940 | $1,188,443 | $476,231 | $744,267 | $1,395,294 | $582,357 | $812,938 | $0 | $139,755 | $128,923 | $10,832 | $0 | $195,816 | $5,796,711 | $508,220 | $5,288,492 |
| 33 | $2,402,372 | $1,183,095 | $504,233 | $715,044 | $1,474,826 | $615,551 | $859,275 | $0 | $178,727 | $161,466 | $17,261 | $0 | $195,485 | $6,002,049 | $514,434 | $5,487,614 |
| 34 | $2,391,508 | $1,175,523 | $533,882 | $682,103 | $1,558,891 | $650,637 | $908,254 | $0 | $221,270 | $195,789 | $25,482 | $0 | $194,822 | $6,216,168 | $521,100 | $5,695,069 |
| 35 | $2,376,162 | $1,165,648 | $565,275 | $645,239 | $1,647,748 | $687,724 | $960,024 | $0 | $267,503 | $231,842 | $35,660 | $0 | $193,811 | $6,439,541 | $528,248 | $5,911,293 |
| 36 | $2,356,175 | $1,153,409 | $598,513 | $604,253 | $1,741,670 | $726,924 | $1,014,746 | $0 | $317,514 | $269,548 | $47,966 | $0 | $192,435 | $6,672,673 | $535,915 | $6,136,758 |
| 37 | $2,331,308 | $1,138,645 | $633,705 | $558,957 | $1,840,945 | $768,359 | $1,072,586 | $0 | $371,450 | $308,879 | $62,571 | $0 | $190,682 | $6,916,082 | $544,137 | $6,371,945 |
| 38 | $2,301,478 | $1,121,338 | $670,967 | $509,173 | $1,945,879 | $812,155 | $1,133,724 | $0 | $429,335 | $349,677 | $79,658 | $0 | $188,540 | $7,170,357 | $552,956 | $6,617,401 |
| 39 | $2,266,636 | $1,101,603 | $710,420 | $454,614 | $2,056,794 | $858,448 | $1,198,346 | $0 | $491,162 | $391,755 | $99,407 | $0 | $186,003 | $7,436,132 | $562,414 | $6,873,718 |
| 40 | $2,226,676 | $1,079,350 | $752,193 | $395,133 | $2,174,031 | $907,379 | $1,266,652 | $0 | $556,975 | $434,975 | $122,001 | $0 | $183,046 | $7,714,057 | $572,558 | $7,141,499 |
| 41 | $2,181,765 | $1,054,633 | $796,422 | $330,711 | $2,297,951 | $959,100 | $1,338,851 | $0 | $626,593 | $478,971 | $147,622 | $0 | $179,671 | $8,004,897 | $583,437 | $7,421,460 |
| 42 | $2,131,788 | $1,027,423 | $843,251 | $261,113 | $2,428,934 | $1,013,769 | $1,415,165 | $0 | $700,026 | $523,581 | $176,445 | $0 | $175,901 | $8,309,392 | $595,105 | $7,714,287 |
| 43 | $2,076,908 | $997,834 | $892,834 | $186,240 | $2,567,383 | $1,071,554 | $1,495,830 | $0 | $777,096 | $568,450 | $208,646 | $0 | $171,725 | $8,628,387 | $607,619 | $8,020,768 |
| 44 | $2,017,137 | $965,903 | $945,333 | $105,901 | $2,713,724 | $1,132,632 | $1,581,092 | $0 | $857,717 | $613,324 | $244,392 | $0 | $167,156 | $8,962,738 | $621,040 | $8,341,698 |
| 45 | $1,952,862 | $931,903 | $1,000,919 | $20,040 | $2,868,406 | $1,197,192 | $1,671,214 | $0 | $941,529 | $657,681 | $283,847 | $0 | $162,196 | $9,313,443 | $635,434 | $8,678,008 |
| 46 | $1,884,220 | $895,932 | $988,288 | $0 | $3,031,906 | $1,265,432 | $1,766,474 | $0 | $1,028,336 | $701,178 | $327,158 | $0 | $156,867 | $9,681,492 | $650,872 | $9,030,620 |
| 47 | $1,811,713 | $858,213 | $953,500 | $0 | $3,204,724 | $1,337,562 | $1,867,163 | $0 | $1,117,676 | $743,215 | $374,461 | $0 | $151,181 | $10,068,021 | $667,429 | $9,400,592 |
| 48 | $1,735,516 | $818,821 | $916,695 | $0 | $3,387,394 | $1,413,803 | $1,973,591 | $0 | $1,209,297 | $783,423 | $425,874 | $0 | $145,188 | $10,474,148 | $685,186 | $9,788,962 |
| 49 | $1,656,064 | $777,962 | $878,102 | $0 | $3,580,475 | $1,494,390 | $2,086,085 | $0 | $1,302,770 | $821,268 | $481,502 | $0 | $138,909 | $10,901,110 | $704,231 | $10,196,878 |
| 50 | $1,573,672 | $735,874 | $837,797 | $0 | $3,784,562 | $1,579,570 | $2,204,992 | $0 | $1,397,734 | $856,305 | $541,429 | $0 | $132,387 | $11,350,181 | $724,657 | $10,625,525 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $264 | $1,046 | $2,922 | $0 | 55.18% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $16,848 | $933 | $541 | $2,140 | $3,396 | $0 | 53.28% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $14,913 | $1,056 | $833 | $3,285 | $3,916 | $0 | 53.43% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $11,447 | $1,191 | $1,153 | $4,482 | $4,491 | $0 | 54.18% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,333 | $1,493 | $5,734 | $5,106 | $0 | 54.86% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $11,332 | $1,473 | $1,835 | $7,043 | $5,777 | $0 | 55.72% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $8,940 | $1,626 | $2,215 | $8,413 | $6,570 | $0 | 57.41% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $9,244 | $1,803 | $2,636 | $9,846 | $7,389 | $0 | 58.57% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $8,028 | $1,992 | $3,091 | $11,344 | $8,260 | $0 | 59.60% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,787 | $2,190 | $3,573 | $12,912 | $9,186 | $0 | 60.54% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $5,522 | $2,375 | $3,948 | $14,551 | $10,169 | $0 | 61.39% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $4,232 | $2,568 | $4,324 | $16,266 | $11,210 | $0 | 62.19% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $2,916 | $2,769 | $4,689 | $18,059 | $12,313 | $0 | 62.94% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $24,114 | $2,977 | $5,002 | $19,935 | $13,480 | $0 | 63.64% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $1,521 | $3,234 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $1,551 | $3,436 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,638 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,848 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $4,071 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $4,307 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $4,557 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $4,821 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $5,078 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $5,253 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $5,436 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $5,627 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $5,827 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $6,035 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $6,230 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $6,431 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $6,639 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $6,854 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $7,077 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $7,307 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $7,546 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $7,795 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $8,052 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $8,320 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $8,599 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $8,890 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $9,194 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $9,512 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $9,845 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $10,194 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $10,562 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $10,949 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $11,357 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $11,788 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $12,245 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $12,729 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
