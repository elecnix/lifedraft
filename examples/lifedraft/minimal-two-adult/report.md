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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $10,550,467 |
| Fill Registered Room No No | $7,171,334 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $10,550,467 | $0 | Fill Registered Room |
| No | No | $0 | $7,171,334 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,550,467 | $12,843,400 | $13,568,057 | $724,657 |  |
| 2 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $10,435,701 | $12,682,445 | $13,407,102 | $724,657 |  |
| 3 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,396,854 | $12,671,329 | $13,395,985 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $10,037,867 | $12,988,182 | $13,712,839 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,037,867 | $12,988,182 | $13,712,839 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $10,008,321 | $12,992,290 | $13,716,946 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,865,722 | $12,031,807 | $12,778,370 | $746,563 |  |
| 8 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,802,947 | $11,927,138 | $12,673,701 | $746,563 |  |
| 9 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,713,730 | $11,861,503 | $12,608,067 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $9,411,229 | $12,243,276 | $12,989,839 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $9,411,229 | $12,243,276 | $12,989,839 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $9,361,259 | $12,149,695 | $12,896,258 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,134,611 | $11,260,051 | $12,006,614 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,092,515 | $11,179,924 | $11,926,487 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $8,992,258 | $11,100,150 | $11,846,713 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $32,791 | $169,504 | $139,814 | $29,689 | $40,280 | $0 | $915,990 | $529,642 | $386,347 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $124,085 | $27,408 | $96,677 | $38,343 | $203,651 | $165,805 | $37,846 | $42,697 | $0 | $1,043,499 | $526,588 | $516,911 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $145,866 | $36,324 | $109,542 | $44,087 | $231,763 | $184,290 | $47,473 | $45,259 | $0 | $1,179,592 | $523,322 | $656,270 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $168,842 | $45,851 | $122,991 | $49,534 | $249,964 | $191,620 | $58,344 | $47,974 | $0 | $1,309,796 | $520,000 | $789,796 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $192,325 | $56,068 | $136,258 | $55,322 | $269,167 | $199,113 | $70,054 | $50,853 | $0 | $1,447,729 | $520,000 | $927,729 |
| 6 | $739,425 | $421,450 | $106,510 | $211,465 | $217,504 | $67,016 | $150,488 | $43,981 | $290,671 | $207,923 | $82,748 | $53,904 | $0 | $1,579,708 | $520,000 | $1,059,708 |
| 7 | $790,879 | $450,356 | $114,148 | $226,375 | $235,877 | $75,438 | $160,439 | $31,080 | $309,190 | $212,940 | $96,250 | $57,138 | $0 | $1,696,008 | $520,000 | $1,176,008 |
| 8 | $854,208 | $486,734 | $120,860 | $246,613 | $262,545 | $89,668 | $172,877 | $16,472 | $335,283 | $224,394 | $110,889 | $60,566 | $0 | $1,841,779 | $520,000 | $1,321,779 |
| 9 | $921,354 | $525,306 | $127,967 | $268,081 | $290,806 | $104,330 | $186,476 | $0 | $362,827 | $236,098 | $126,730 | $64,200 | $0 | $1,996,176 | $520,000 | $1,476,176 |
| 10 | $992,543 | $566,203 | $135,491 | $290,850 | $320,753 | $118,658 | $202,095 | $0 | $391,902 | $248,062 | $143,840 | $68,052 | $0 | $2,178,189 | $520,000 | $1,658,189 |
| 11 | $1,068,016 | $609,561 | $143,458 | $314,997 | $352,361 | $133,968 | $218,393 | $0 | $422,590 | $260,300 | $162,290 | $72,135 | $0 | $2,371,911 | $520,000 | $1,851,911 |
| 12 | $1,148,026 | $655,526 | $151,893 | $340,606 | $385,714 | $150,319 | $235,396 | $0 | $454,980 | $272,825 | $182,155 | $76,463 | $0 | $2,578,056 | $520,000 | $2,058,056 |
| 13 | $1,232,841 | $704,255 | $160,825 | $367,762 | $420,913 | $167,773 | $253,139 | $0 | $489,162 | $285,651 | $203,511 | $81,051 | $0 | $2,797,391 | $520,000 | $2,277,391 |
| 14 | $1,322,747 | $755,909 | $170,281 | $396,557 | $458,109 | $186,398 | $271,711 | $0 | $525,556 | $299,113 | $226,443 | $85,914 | $0 | $3,031,419 | $520,000 | $2,511,419 |
| 15 | $1,404,139 | $801,759 | $180,294 | $422,086 | $487,078 | $198,828 | $288,250 | $0 | $558,246 | $307,495 | $250,751 | $91,069 | $0 | $3,202,694 | $520,000 | $2,682,694 |
| 16 | $1,492,180 | $852,125 | $190,895 | $449,160 | $517,755 | $212,003 | $305,752 | $0 | $592,840 | $316,275 | $276,566 | $96,533 | $0 | $3,386,291 | $518,084 | $2,868,207 |
| 17 | $1,458,806 | $827,626 | $155,609 | $475,570 | $547,267 | $224,087 | $323,180 | $0 | $596,023 | $292,186 | $303,836 | $102,325 | $0 | $3,430,261 | $493,692 | $2,936,569 |
| 18 | $1,423,469 | $800,194 | $119,741 | $503,534 | $578,461 | $236,860 | $341,601 | $0 | $584,304 | $253,051 | $331,254 | $108,465 | $0 | $3,461,595 | $454,675 | $3,006,920 |
| 19 | $1,386,055 | $769,627 | $83,286 | $533,142 | $611,434 | $250,361 | $361,073 | $0 | $617,185 | $259,054 | $358,132 | $114,973 | $0 | $3,539,921 | $457,008 | $3,082,914 |
| 20 | $1,376,087 | $744,619 | $66,977 | $564,490 | $646,285 | $264,631 | $381,654 | $0 | $651,921 | $265,399 | $386,522 | $121,871 | $0 | $3,652,272 | $459,509 | $3,192,762 |
| 21 | $1,365,532 | $716,557 | $51,293 | $597,682 | $683,124 | $279,715 | $403,408 | $0 | $688,616 | $272,105 | $416,510 | $129,183 | $0 | $3,770,988 | $462,193 | $3,308,796 |
| 22 | $1,383,381 | $696,246 | $54,309 | $632,826 | $722,062 | $295,659 | $426,402 | $0 | $727,380 | $279,193 | $448,187 | $136,934 | $0 | $3,925,456 | $465,070 | $3,460,385 |
| 23 | $1,402,279 | $674,740 | $57,502 | $670,036 | $763,219 | $312,512 | $450,707 | $0 | $768,330 | $286,684 | $481,646 | $145,150 | $0 | $4,088,738 | $468,157 | $3,620,581 |
| 24 | $1,422,288 | $651,970 | $60,884 | $709,434 | $806,723 | $330,325 | $476,398 | $0 | $811,591 | $294,601 | $516,989 | $153,860 | $0 | $4,261,339 | $471,467 | $3,789,872 |
| 25 | $1,443,474 | $627,861 | $64,464 | $751,149 | $852,706 | $349,153 | $503,552 | $0 | $857,291 | $302,968 | $554,323 | $163,091 | $0 | $4,443,789 | $475,017 | $3,968,772 |
| 26 | $1,465,905 | $602,335 | $68,254 | $795,317 | $901,310 | $369,055 | $532,255 | $0 | $905,568 | $311,810 | $593,758 | $172,877 | $0 | $4,636,653 | $478,824 | $4,157,829 |
| 27 | $1,489,656 | $575,307 | $72,267 | $842,081 | $952,685 | $390,091 | $562,593 | $0 | $956,569 | $321,155 | $635,414 | $183,249 | $0 | $4,840,524 | $482,908 | $4,357,616 |
| 28 | $1,497,156 | $577,321 | $76,517 | $843,318 | $1,006,988 | $412,327 | $594,661 | $0 | $1,023,560 | $344,144 | $679,416 | $0 | $183,249 | $5,040,502 | $487,288 | $4,553,214 |
| 29 | $1,502,783 | $578,533 | $81,016 | $843,234 | $1,064,386 | $435,829 | $628,557 | $0 | $1,096,048 | $369,548 | $726,500 | $0 | $183,988 | $5,251,966 | $491,985 | $4,759,982 |
| 30 | $1,506,365 | $578,880 | $85,780 | $841,705 | $1,125,056 | $460,671 | $664,385 | $0 | $1,174,391 | $397,473 | $776,918 | $0 | $184,496 | $5,474,536 | $497,022 | $4,977,514 |
| 31 | $1,507,734 | $578,301 | $90,823 | $838,609 | $1,189,184 | $486,930 | $702,254 | $0 | $1,258,954 | $428,014 | $830,940 | $0 | $184,751 | $5,708,814 | $502,425 | $5,206,389 |
| 32 | $1,506,730 | $576,740 | $96,164 | $833,826 | $1,256,968 | $514,685 | $742,283 | $0 | $1,350,109 | $461,257 | $888,852 | $0 | $184,732 | $5,955,445 | $508,220 | $5,447,225 |
| 33 | $1,503,205 | $574,145 | $101,818 | $827,242 | $1,328,615 | $544,022 | $784,593 | $0 | $1,448,236 | $497,279 | $950,957 | $0 | $184,419 | $6,215,114 | $514,434 | $5,700,680 |
| 34 | $1,497,022 | $570,470 | $107,805 | $818,747 | $1,404,346 | $575,031 | $829,315 | $0 | $1,553,718 | $536,142 | $1,017,576 | $0 | $183,795 | $6,488,557 | $521,100 | $5,967,457 |
| 35 | $1,488,060 | $565,678 | $114,144 | $808,238 | $1,484,394 | $607,808 | $876,586 | $0 | $1,666,945 | $577,898 | $1,089,047 | $0 | $182,841 | $6,776,557 | $528,248 | $6,248,309 |
| 36 | $1,476,218 | $559,739 | $120,856 | $795,623 | $1,569,004 | $642,453 | $926,551 | $0 | $1,788,307 | $622,581 | $1,165,726 | $0 | $181,543 | $7,079,951 | $535,915 | $6,544,036 |
| 37 | $1,461,355 | $552,574 | $127,962 | $780,819 | $1,658,437 | $679,073 | $979,365 | $0 | $1,918,242 | $670,253 | $1,247,989 | $0 | $179,889 | $7,399,619 | $544,137 | $6,855,482 |
| 38 | $1,443,413 | $544,175 | $135,486 | $763,752 | $1,752,968 | $717,780 | $1,035,188 | $0 | $2,057,143 | $720,915 | $1,336,228 | $0 | $177,868 | $7,736,517 | $552,956 | $7,183,561 |
| 39 | $1,422,326 | $534,597 | $143,453 | $744,275 | $1,852,887 | $758,693 | $1,094,194 | $0 | $2,205,433 | $774,577 | $1,430,856 | $0 | $175,474 | $8,091,657 | $562,414 | $7,529,243 |
| 40 | $1,398,033 | $523,798 | $151,888 | $722,347 | $1,958,502 | $801,939 | $1,156,563 | $0 | $2,363,547 | $831,241 | $1,532,306 | $0 | $172,685 | $8,466,095 | $572,558 | $7,893,537 |
| 41 | $1,370,652 | $511,803 | $160,819 | $698,029 | $2,070,137 | $847,649 | $1,222,487 | $0 | $2,531,813 | $890,784 | $1,641,029 | $0 | $169,501 | $8,861,019 | $583,437 | $8,277,582 |
| 42 | $1,340,098 | $498,599 | $170,275 | $671,224 | $2,188,134 | $895,965 | $1,292,169 | $0 | $2,710,731 | $953,238 | $1,757,493 | $0 | $165,944 | $9,277,651 | $595,105 | $8,682,546 |
| 43 | $1,306,468 | $484,239 | $180,287 | $641,942 | $2,312,858 | $947,035 | $1,365,823 | $0 | $2,900,691 | $1,018,505 | $1,882,186 | $0 | $162,004 | $9,717,297 | $607,619 | $9,109,678 |
| 44 | $1,269,759 | $468,744 | $190,888 | $610,127 | $2,444,691 | $1,001,016 | $1,443,675 | $0 | $3,102,185 | $1,086,566 | $2,015,618 | $0 | $157,695 | $10,181,333 | $621,040 | $9,560,293 |
| 45 | $1,230,190 | $452,244 | $202,112 | $575,834 | $2,584,038 | $1,058,074 | $1,525,964 | $0 | $3,315,564 | $1,157,246 | $2,158,319 | $0 | $153,015 | $10,671,257 | $635,434 | $10,035,823 |
| 46 | $1,187,839 | $434,787 | $213,997 | $539,055 | $2,731,328 | $1,118,384 | $1,612,944 | $0 | $3,541,317 | $1,230,483 | $2,310,835 | $0 | $147,988 | $11,188,636 | $650,872 | $10,537,764 |
| 47 | $1,143,027 | $416,483 | $226,580 | $499,965 | $2,887,014 | $1,182,132 | $1,704,882 | $0 | $3,779,782 | $1,306,047 | $2,473,735 | $0 | $142,623 | $11,735,174 | $667,429 | $11,067,745 |
| 48 | $1,095,866 | $397,366 | $239,903 | $458,597 | $3,051,574 | $1,249,514 | $1,802,060 | $0 | $4,031,485 | $1,383,880 | $2,647,605 | $0 | $136,970 | $12,312,648 | $685,186 | $11,627,461 |
| 49 | $1,046,631 | $377,538 | $254,009 | $415,084 | $3,225,514 | $1,320,736 | $1,904,778 | $0 | $4,296,865 | $1,463,811 | $2,833,053 | $0 | $131,047 | $12,922,947 | $704,231 | $12,218,716 |
| 50 | $995,495 | $357,113 | $268,945 | $369,437 | $3,409,368 | $1,396,018 | $2,013,350 | $0 | $4,576,475 | $1,545,765 | $3,030,709 | $0 | $124,893 | $13,568,057 | $724,657 | $12,843,400 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $230 | $1,046 | $2,848 | $0 | 48.07% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $17,811 | $933 | $486 | $2,140 | $3,279 | $0 | 47.82% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $1,045 | $763 | $3,285 | $3,770 | $0 | 48.97% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,165 | $1,072 | $4,482 | $4,322 | $0 | 50.40% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,296 | $1,405 | $5,734 | $4,919 | $0 | 51.61% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $7,700 | $1,434 | $1,744 | $7,043 | $5,579 | $0 | 52.91% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $3,229 | $1,557 | $2,119 | $8,413 | $6,360 | $0 | 54.92% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $6,636 | $1,694 | $2,538 | $9,846 | $7,174 | $0 | 56.39% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $6,673 | $1,851 | $2,991 | $11,344 | $8,042 | $0 | 57.68% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $2,016 | $3,472 | $12,912 | $8,966 | $0 | 58.82% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $2,192 | $3,856 | $14,551 | $9,946 | $0 | 59.86% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $2,377 | $4,231 | $16,266 | $10,985 | $0 | 60.81% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $2,574 | $4,606 | $18,059 | $12,086 | $0 | 61.68% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $2,781 | $4,919 | $19,935 | $13,252 | $0 | 62.50% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $2,974 | $0 | $21,897 | $14,602 | $0 | 63.80% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,158 | $0 | $23,026 | $15,290 | $0 | 64.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,344 | $0 | $23,026 | $15,113 | $0 | 64.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,392 | $0 | $23,026 | $14,929 | $0 | 64.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,444 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,498 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,590 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,688 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $3,826 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $3,972 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,127 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,290 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,463 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $4,646 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $4,818 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $4,996 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,183 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,377 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $5,579 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $5,790 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,009 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,239 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,478 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $6,729 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $6,991 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,265 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $7,553 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $7,855 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,173 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $8,506 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $8,858 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,228 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $9,619 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,033 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $10,470 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $10,932 | $0 | $23,026 | $14,826 | $0 | 64.39% | $0 |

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
