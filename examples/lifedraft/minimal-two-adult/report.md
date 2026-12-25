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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $13,113,058 |
| Fill Registered Room No No | $9,451,704 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $13,113,058 | $0 | Fill Registered Room |
| No | No | $0 | $9,451,704 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $13,113,058 | $15,883,520 | $16,608,177 | $724,657 |  |
| 2 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,938,576 | $15,688,856 | $16,413,512 | $724,657 |  |
| 3 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $12,756,448 | $15,492,673 | $16,217,329 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $12,387,088 | $15,767,376 | $16,492,033 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $12,387,088 | $15,767,376 | $16,492,033 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $12,266,002 | $15,629,226 | $16,353,883 | $724,657 |  |
| 7 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,748,775 | $14,240,400 | $14,986,963 | $746,563 |  |
| 8 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,615,526 | $14,091,385 | $14,837,948 | $746,563 |  |
| 9 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,523,340 | $14,010,842 | $14,735,499 | $724,657 |  |
| 10 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,491,612 | $13,924,805 | $14,671,368 | $746,563 |  |
| 11 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,372,641 | $13,842,647 | $14,567,303 | $724,657 |  |
| 12 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $11,343,816 | $13,807,551 | $14,532,208 | $724,657 |  |
| 13 | smith_deduct_later | 80.0% | $11,113,282 | $14,225,789 | $14,972,352 | $746,563 |  |
| 14 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $11,113,282 | $14,225,789 | $14,972,352 | $746,563 |  |
| 15 | readvance_priority | 80.0% | $11,111,756 | $14,248,976 | $14,995,539 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,005 | $228,207 | $197,309 | $30,898 | $40,280 | $0 | $969,468 | $529,642 | $439,825 |
| 2 | $521,881 | $299,431 | $72,837 | $149,613 | $124,090 | $27,411 | $96,680 | $36,478 | $267,119 | $225,360 | $41,759 | $42,697 | $0 | $1,117,954 | $526,588 | $591,366 |
| 3 | $575,001 | $329,309 | $81,184 | $164,508 | $145,881 | $36,332 | $109,550 | $42,187 | $299,048 | $244,736 | $54,311 | $45,259 | $0 | $1,260,351 | $523,322 | $737,029 |
| 4 | $627,437 | $358,861 | $89,333 | $179,243 | $168,713 | $45,867 | $122,846 | $47,647 | $321,103 | $252,815 | $68,288 | $47,974 | $0 | $1,395,565 | $520,000 | $875,565 |
| 5 | $683,329 | $390,354 | $98,028 | $194,947 | $193,137 | $56,095 | $137,042 | $53,493 | $344,456 | $261,174 | $83,283 | $50,853 | $0 | $1,540,277 | $520,000 | $1,020,277 |
| 6 | $758,050 | $438,017 | $107,304 | $212,730 | $220,511 | $67,059 | $153,452 | $42,527 | $376,200 | $276,737 | $99,463 | $53,904 | $0 | $1,701,310 | $520,000 | $1,181,310 |
| 7 | $827,369 | $483,825 | $115,289 | $228,255 | $247,558 | $78,700 | $168,858 | $30,052 | $399,940 | $283,011 | $116,929 | $57,138 | $0 | $1,850,274 | $520,000 | $1,330,274 |
| 8 | $913,135 | $539,162 | $125,721 | $248,252 | $278,988 | $91,266 | $187,722 | $15,928 | $435,430 | $299,755 | $135,675 | $60,566 | $0 | $2,033,563 | $520,000 | $1,513,563 |
| 9 | $1,005,323 | $598,927 | $136,840 | $269,556 | $311,373 | $104,709 | $206,664 | $0 | $474,571 | $318,510 | $156,061 | $64,200 | $0 | $2,229,708 | $520,000 | $1,709,708 |
| 10 | $1,086,480 | $645,546 | $148,687 | $292,248 | $345,858 | $119,084 | $226,775 | $0 | $508,211 | $329,957 | $178,255 | $68,052 | $0 | $2,431,234 | $520,000 | $1,911,234 |
| 11 | $1,172,851 | $695,134 | $161,306 | $316,410 | $382,644 | $134,446 | $248,198 | $0 | $543,812 | $341,809 | $202,003 | $72,135 | $0 | $2,646,388 | $520,000 | $2,126,388 |
| 12 | $1,264,750 | $747,871 | $174,746 | $342,133 | $421,869 | $150,855 | $271,013 | $0 | $581,482 | $354,086 | $227,396 | $76,463 | $0 | $2,876,015 | $520,000 | $2,356,015 |
| 13 | $1,362,511 | $803,947 | $189,054 | $369,511 | $463,677 | $168,375 | $295,302 | $0 | $621,336 | $366,806 | $254,530 | $81,051 | $0 | $3,121,015 | $520,000 | $2,601,015 |
| 14 | $1,466,489 | $863,561 | $204,285 | $398,643 | $508,224 | $187,071 | $321,152 | $0 | $663,492 | $379,987 | $283,505 | $85,914 | $0 | $3,382,337 | $520,000 | $2,862,337 |
| 15 | $1,556,333 | $915,741 | $216,297 | $424,295 | $540,049 | $199,540 | $340,509 | $0 | $703,962 | $389,804 | $314,158 | $91,069 | $0 | $3,573,248 | $520,000 | $3,053,248 |
| 16 | $1,653,323 | $972,809 | $229,015 | $451,499 | $573,746 | $212,755 | $360,990 | $0 | $746,776 | $400,100 | $346,675 | $96,533 | $0 | $3,762,585 | $503,074 | $3,259,510 |
| 17 | $1,629,424 | $955,406 | $195,971 | $478,047 | $606,449 | $224,883 | $381,567 | $0 | $782,789 | $401,762 | $381,027 | $102,325 | $0 | $3,845,635 | $493,692 | $3,351,943 |
| 18 | $1,604,120 | $935,488 | $162,476 | $506,156 | $641,017 | $237,701 | $403,316 | $0 | $781,740 | $364,705 | $417,035 | $108,465 | $0 | $3,900,978 | $454,675 | $3,446,303 |
| 19 | $1,577,328 | $912,877 | $128,533 | $535,918 | $677,555 | $251,250 | $426,305 | $0 | $825,758 | $372,762 | $452,995 | $114,973 | $0 | $4,004,557 | $457,008 | $3,547,550 |
| 20 | $1,580,826 | $896,808 | $116,588 | $567,430 | $716,176 | $265,571 | $450,605 | $0 | $872,258 | $381,278 | $490,980 | $121,871 | $0 | $4,145,832 | $459,509 | $3,686,323 |
| 21 | $1,584,530 | $878,210 | $105,524 | $600,795 | $756,998 | $280,709 | $476,289 | $0 | $921,381 | $390,277 | $531,104 | $129,183 | $0 | $4,295,140 | $462,193 | $3,832,947 |
| 22 | $1,620,338 | $872,487 | $111,729 | $636,122 | $800,147 | $296,709 | $503,438 | $0 | $973,274 | $399,786 | $573,488 | $136,934 | $0 | $4,484,823 | $465,070 | $4,019,753 |
| 23 | $1,658,252 | $866,428 | $118,299 | $673,526 | $845,755 | $313,621 | $532,134 | $0 | $1,028,094 | $409,836 | $618,258 | $145,150 | $0 | $4,685,353 | $468,157 | $4,217,196 |
| 24 | $1,698,395 | $860,012 | $125,255 | $713,129 | $893,963 | $331,498 | $562,465 | $0 | $1,086,006 | $420,455 | $665,551 | $153,860 | $0 | $4,897,351 | $471,467 | $4,425,884 |
| 25 | $1,740,899 | $853,218 | $132,620 | $755,061 | $944,919 | $350,393 | $594,526 | $0 | $1,147,184 | $431,678 | $715,507 | $163,091 | $0 | $5,121,472 | $475,017 | $4,646,455 |
| 26 | $1,785,902 | $846,026 | $140,418 | $799,458 | $998,779 | $370,366 | $628,414 | $0 | $1,211,813 | $443,536 | $768,277 | $172,877 | $0 | $5,358,410 | $478,824 | $4,879,586 |
| 27 | $1,833,551 | $838,410 | $148,675 | $846,467 | $1,055,710 | $391,476 | $664,233 | $0 | $1,280,087 | $456,067 | $824,021 | $183,249 | $0 | $5,608,899 | $482,908 | $5,125,991 |
| 28 | $1,842,457 | $841,345 | $157,417 | $843,695 | $1,115,885 | $413,791 | $702,094 | $0 | $1,383,085 | $500,180 | $882,905 | $0 | $194,244 | $5,863,040 | $487,288 | $5,375,752 |
| 29 | $1,849,029 | $843,112 | $166,673 | $839,245 | $1,179,491 | $437,377 | $742,114 | $0 | $1,501,636 | $555,110 | $946,527 | $0 | $195,027 | $6,127,640 | $491,985 | $5,635,656 |
| 30 | $1,853,055 | $843,617 | $176,473 | $832,965 | $1,246,722 | $462,307 | $784,414 | $0 | $1,629,258 | $613,656 | $1,015,602 | $0 | $195,566 | $6,406,395 | $497,022 | $5,909,373 |
| 31 | $1,854,332 | $842,774 | $186,850 | $824,708 | $1,317,785 | $488,659 | $829,126 | $0 | $1,766,508 | $675,960 | $1,090,548 | $0 | $195,836 | $6,700,081 | $502,425 | $6,197,656 |
| 32 | $1,852,663 | $840,498 | $197,837 | $814,328 | $1,392,898 | $516,512 | $876,386 | $0 | $1,913,958 | $742,151 | $1,171,807 | $0 | $195,816 | $7,009,525 | $508,220 | $6,501,306 |
| 33 | $1,847,869 | $836,716 | $209,469 | $801,683 | $1,472,294 | $545,953 | $926,340 | $0 | $2,072,193 | $812,343 | $1,259,849 | $0 | $195,485 | $7,335,610 | $514,434 | $6,821,175 |
| 34 | $1,839,784 | $831,361 | $221,786 | $786,636 | $1,556,214 | $577,073 | $979,142 | $0 | $2,241,806 | $886,636 | $1,355,170 | $0 | $194,822 | $7,679,272 | $521,100 | $7,158,172 |
| 35 | $1,828,262 | $824,378 | $234,827 | $769,057 | $1,644,919 | $609,966 | $1,034,953 | $0 | $2,423,403 | $965,110 | $1,458,293 | $0 | $193,811 | $8,041,511 | $528,248 | $7,513,263 |
| 36 | $1,813,181 | $815,722 | $248,635 | $748,825 | $1,738,679 | $644,734 | $1,093,945 | $0 | $2,617,598 | $1,047,828 | $1,569,770 | $0 | $192,435 | $8,423,390 | $535,915 | $7,887,476 |
| 37 | $1,794,362 | $805,280 | $263,255 | $725,826 | $1,837,784 | $681,484 | $1,156,300 | $0 | $2,825,072 | $1,134,892 | $1,690,179 | $0 | $190,682 | $8,826,023 | $544,137 | $8,281,886 |
| 38 | $1,771,736 | $793,040 | $278,734 | $699,962 | $1,942,537 | $720,328 | $1,222,209 | $0 | $3,046,452 | $1,226,320 | $1,820,133 | $0 | $188,540 | $9,250,616 | $552,956 | $8,697,660 |
| 39 | $1,745,251 | $779,083 | $295,124 | $671,045 | $2,053,262 | $761,387 | $1,291,875 | $0 | $3,282,386 | $1,322,117 | $1,960,269 | $0 | $186,003 | $9,698,451 | $562,414 | $9,136,037 |
| 40 | $1,714,828 | $763,345 | $312,477 | $639,006 | $2,170,298 | $804,786 | $1,365,512 | $0 | $3,533,584 | $1,422,325 | $2,111,259 | $0 | $183,046 | $10,170,872 | $572,558 | $9,598,314 |
| 41 | $1,680,601 | $745,865 | $330,851 | $603,886 | $2,294,005 | $850,659 | $1,443,346 | $0 | $3,800,443 | $1,526,639 | $2,273,804 | $0 | $179,671 | $10,669,187 | $583,437 | $10,085,749 |
| 42 | $1,642,476 | $726,621 | $350,305 | $565,550 | $2,424,763 | $899,146 | $1,525,617 | $0 | $4,083,703 | $1,635,079 | $2,448,624 | $0 | $175,901 | $11,194,885 | $595,105 | $10,599,780 |
| 43 | $1,600,576 | $705,695 | $370,902 | $523,979 | $2,562,974 | $950,398 | $1,612,577 | $0 | $4,384,045 | $1,747,571 | $2,636,475 | $0 | $171,725 | $11,749,630 | $607,619 | $11,142,011 |
| 44 | $1,554,906 | $683,112 | $392,712 | $479,082 | $2,709,064 | $1,004,570 | $1,704,494 | $0 | $4,702,255 | $1,864,114 | $2,838,141 | $0 | $167,156 | $12,335,139 | $621,040 | $11,714,099 |
| 45 | $1,505,753 | $659,067 | $415,803 | $430,883 | $2,863,481 | $1,061,831 | $1,801,650 | $0 | $5,038,980 | $1,984,535 | $3,054,445 | $0 | $162,196 | $12,953,317 | $635,434 | $12,317,883 |
| 46 | $1,453,219 | $633,627 | $440,252 | $379,340 | $3,026,699 | $1,122,355 | $1,904,344 | $0 | $5,395,029 | $2,108,791 | $3,286,238 | $0 | $156,867 | $13,606,123 | $650,872 | $12,955,251 |
| 47 | $1,397,694 | $606,951 | $466,139 | $324,604 | $3,199,221 | $1,186,330 | $2,012,891 | $0 | $5,771,086 | $2,236,677 | $3,534,409 | $0 | $151,181 | $14,295,724 | $667,429 | $13,628,295 |
| 48 | $1,339,312 | $579,092 | $493,548 | $266,672 | $3,381,577 | $1,253,950 | $2,127,626 | $0 | $6,168,030 | $2,368,151 | $3,799,879 | $0 | $145,188 | $15,024,326 | $685,186 | $14,339,140 |
| 49 | $1,278,410 | $550,195 | $522,569 | $205,646 | $3,574,326 | $1,325,426 | $2,248,901 | $0 | $6,586,684 | $2,503,075 | $4,083,608 | $0 | $138,909 | $15,794,318 | $704,231 | $15,090,087 |
| 50 | $1,215,219 | $520,430 | $553,296 | $141,494 | $3,778,063 | $1,400,975 | $2,377,088 | $0 | $7,027,972 | $2,641,376 | $4,386,596 | $0 | $132,387 | $16,608,177 | $724,657 | $15,883,520 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $264 | $1,046 | $2,922 | $0 | 55.18% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $19,259 | $934 | $541 | $2,140 | $3,395 | $0 | 53.24% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,933 | $1,047 | $831 | $3,285 | $3,913 | $0 | 53.32% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $7,778 | $1,168 | $1,148 | $4,482 | $4,482 | $0 | 53.98% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,934 | $1,300 | $1,485 | $5,734 | $5,088 | $0 | 54.56% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $15,034 | $1,442 | $1,849 | $7,043 | $5,749 | $0 | 55.32% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $11,132 | $1,592 | $2,271 | $8,413 | $6,525 | $0 | 56.87% | $25,133 |
| 8 | 47.46% | 36.12% | 11.34% | $16,181 | $1,780 | $2,682 | $9,846 | $7,274 | $0 | 57.40% | $26,287 |
| 9 | 47.46% | 36.12% | 11.34% | $16,796 | $1,978 | $3,117 | $11,344 | $8,066 | $0 | 57.89% | $27,495 |
| 10 | 47.46% | 36.12% | 11.34% | $9,149 | $2,187 | $3,575 | $12,912 | $8,903 | $0 | 58.34% | $28,758 |
| 11 | 47.46% | 36.12% | 11.34% | $9,332 | $2,389 | $4,059 | $14,551 | $9,788 | $0 | 58.77% | $30,079 |
| 12 | 47.46% | 36.12% | 11.34% | $9,518 | $2,604 | $4,569 | $16,266 | $10,721 | $0 | 59.18% | $31,461 |
| 13 | 47.46% | 36.12% | 11.34% | $9,709 | $2,833 | $5,106 | $18,059 | $11,707 | $0 | 59.58% | $32,906 |
| 14 | 47.46% | 36.12% | 11.34% | $9,903 | $3,076 | $5,673 | $19,935 | $12,747 | $0 | 59.96% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $3,297 | $0 | $21,897 | $14,053 | $0 | 61.29% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,500 | $0 | $23,026 | $14,719 | $0 | 61.91% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,705 | $0 | $23,026 | $14,543 | $0 | 61.91% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,775 | $0 | $23,026 | $14,358 | $0 | 61.91% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,848 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,925 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $4,046 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $4,172 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,345 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,527 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,720 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,924 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $5,139 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,367 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,559 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,757 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,964 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $6,179 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,402 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,634 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,876 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $7,129 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $7,392 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,667 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,954 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $8,254 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,569 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,899 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $9,245 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,610 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,993 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $10,397 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,824 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $11,275 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,752 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $12,257 | $0 | $23,026 | $14,255 | $0 | 61.91% | $0 |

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
