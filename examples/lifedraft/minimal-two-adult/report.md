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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $12,174,641 |
| Fill Registered Room No No | $9,411,516 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $12,174,641 | $0 | Fill Registered Room |
| No | No | $0 | $9,411,516 | $0 | Fill Registered Room |

## 5 Best Plans for Each Job Choice

| # | Job choice | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Primary promoted to director | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $12,174,641 | $14,922,535 | $15,647,192 | $724,657 |  |
| 2 | Primary promoted to director | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $12,021,230 | $14,750,681 | $15,475,338 | $724,657 |  |
| 3 | Primary promoted to director | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,984,495 | $14,720,152 | $15,444,809 | $724,657 |  |
| 4 | Primary promoted to director | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,885,787 | $14,599,785 | $15,324,442 | $724,657 |  |
| 5 | Primary promoted to director | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,817,180 | $14,533,129 | $15,257,786 | $724,657 |  |
| 11 | Stay at current jobs | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,325,600 | $13,882,189 | $14,628,752 | $746,563 |  |
| 12 | Stay at current jobs | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $11,250,240 | $13,819,753 | $14,566,316 | $746,563 |  |
| 13 | Stay at current jobs | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,192,000 | $13,731,769 | $14,478,332 | $746,563 |  |
| 14 | Stay at current jobs | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $11,098,535 | $13,649,755 | $14,396,318 | $746,563 |  |
| 15 | Stay at current jobs | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $11,084,783 | $13,581,815 | $14,328,378 | $746,563 |  |
| 21 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,382,115 | $12,912,812 | $13,637,469 | $724,657 |  |
| 22 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,308,352 | $12,811,698 | $13,536,355 | $724,657 |  |
| 23 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,269,288 | $12,789,847 | $13,514,503 | $724,657 |  |
| 24 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,239,943 | $12,753,148 | $13,477,805 | $724,657 |  |
| 25 | Primary laid off, EI then re-employed at the 12-month non-compete expiry (#767) | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $10,204,909 | $12,670,881 | $13,395,537 | $724,657 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,005 | $226,806 | $195,908 | $30,898 | $40,280 | $0 | $968,067 | $529,642 | $438,425 |
| 2 | $521,617 | $299,286 | $72,789 | $149,542 | $124,085 | $27,408 | $96,677 | $36,449 | $264,012 | $222,320 | $41,692 | $42,697 | $0 | $1,113,423 | $526,588 | $586,835 |
| 3 | $574,190 | $328,865 | $81,038 | $164,288 | $145,866 | $36,324 | $109,542 | $42,080 | $295,343 | $241,249 | $54,095 | $45,259 | $0 | $1,252,968 | $523,322 | $729,645 |
| 4 | $625,774 | $357,951 | $89,032 | $178,792 | $168,842 | $45,851 | $122,991 | $47,406 | $316,937 | $249,046 | $67,891 | $47,974 | $0 | $1,386,797 | $520,000 | $866,797 |
| 5 | $680,485 | $388,798 | $97,513 | $194,174 | $192,325 | $56,068 | $136,258 | $53,067 | $339,714 | $257,032 | $82,682 | $50,853 | $0 | $1,528,540 | $520,000 | $1,008,540 |
| 6 | $752,576 | $434,600 | $106,510 | $211,465 | $220,392 | $67,016 | $153,375 | $42,188 | $367,867 | $269,246 | $98,620 | $53,904 | $0 | $1,684,044 | $520,000 | $1,164,044 |
| 7 | $818,679 | $478,156 | $114,148 | $226,375 | $245,208 | $78,639 | $166,569 | $29,813 | $390,504 | $274,831 | $115,674 | $57,138 | $0 | $1,826,469 | $520,000 | $1,306,469 |
| 8 | $898,288 | $530,814 | $120,860 | $246,613 | $278,657 | $91,182 | $187,475 | $15,801 | $420,990 | $286,937 | $134,053 | $60,566 | $0 | $2,000,688 | $520,000 | $1,480,688 |
| 9 | $983,486 | $587,439 | $127,967 | $268,081 | $310,980 | $104,599 | $206,381 | $0 | $456,345 | $302,509 | $153,836 | $64,200 | $0 | $2,186,091 | $520,000 | $1,666,091 |
| 10 | $1,058,329 | $631,988 | $135,491 | $290,850 | $342,077 | $118,942 | $223,135 | $0 | $490,432 | $315,184 | $175,248 | $68,052 | $0 | $2,378,342 | $520,000 | $1,858,342 |
| 11 | $1,137,670 | $679,215 | $143,458 | $314,997 | $374,900 | $134,268 | $240,632 | $0 | $526,401 | $328,171 | $198,231 | $72,135 | $0 | $2,582,865 | $520,000 | $2,062,865 |
| 12 | $1,221,775 | $729,276 | $151,893 | $340,606 | $409,538 | $150,636 | $258,902 | $0 | $564,355 | $341,485 | $222,870 | $76,463 | $0 | $2,800,404 | $520,000 | $2,280,404 |
| 13 | $1,310,927 | $782,341 | $160,825 | $367,762 | $446,094 | $168,108 | $277,986 | $0 | $604,400 | $355,142 | $249,258 | $81,051 | $0 | $3,031,757 | $520,000 | $2,511,757 |
| 14 | $1,405,424 | $838,586 | $170,281 | $396,557 | $484,726 | $186,752 | $297,974 | $0 | $647,045 | $369,554 | $277,491 | $85,914 | $0 | $3,278,539 | $520,000 | $2,758,539 |
| 15 | $1,491,678 | $889,298 | $180,294 | $422,086 | $515,212 | $199,203 | $316,009 | $0 | $686,587 | $379,199 | $307,388 | $91,069 | $0 | $3,463,534 | $520,000 | $2,943,534 |
| 16 | $1,584,866 | $944,811 | $190,895 | $449,160 | $547,493 | $212,399 | $335,094 | $0 | $728,421 | $389,315 | $339,106 | $96,533 | $0 | $3,646,616 | $503,074 | $3,143,542 |
| 17 | $1,556,942 | $925,762 | $155,609 | $475,570 | $578,700 | $224,506 | $354,194 | $0 | $758,969 | $386,356 | $372,613 | $102,325 | $0 | $3,722,776 | $493,692 | $3,229,085 |
| 18 | $1,527,376 | $904,101 | $119,741 | $503,534 | $611,686 | $237,302 | $374,383 | $0 | $756,552 | $349,026 | $407,526 | $108,465 | $0 | $3,770,975 | $454,675 | $3,316,300 |
| 19 | $1,496,071 | $879,644 | $83,286 | $533,142 | $646,552 | $250,829 | $395,723 | $0 | $799,149 | $356,822 | $442,327 | $114,973 | $0 | $3,867,020 | $457,008 | $3,410,012 |
| 20 | $1,492,572 | $861,105 | $66,977 | $564,490 | $683,405 | $265,126 | $418,279 | $0 | $844,148 | $365,060 | $479,088 | $121,871 | $0 | $3,998,104 | $459,509 | $3,538,595 |
| 21 | $1,488,867 | $839,892 | $51,293 | $597,682 | $722,360 | $280,238 | $442,121 | $0 | $891,685 | $373,766 | $517,919 | $129,183 | $0 | $4,136,629 | $462,193 | $3,674,436 |
| 22 | $1,513,968 | $826,833 | $54,309 | $632,826 | $763,534 | $296,212 | $467,322 | $0 | $941,904 | $382,967 | $558,937 | $136,934 | $0 | $4,312,039 | $465,070 | $3,846,968 |
| 23 | $1,540,544 | $813,006 | $57,502 | $670,036 | $807,055 | $313,096 | $493,960 | $0 | $994,954 | $392,690 | $602,264 | $145,150 | $0 | $4,497,464 | $468,157 | $4,029,307 |
| 24 | $1,568,684 | $798,366 | $60,884 | $709,434 | $853,058 | $330,942 | $522,115 | $0 | $1,050,997 | $402,965 | $648,032 | $153,860 | $0 | $4,693,475 | $471,467 | $4,222,009 |
| 25 | $1,598,477 | $782,865 | $64,464 | $751,149 | $901,682 | $349,806 | $551,876 | $0 | $1,110,201 | $413,823 | $696,378 | $163,091 | $0 | $4,900,679 | $475,017 | $4,425,662 |
| 26 | $1,630,023 | $766,452 | $68,254 | $795,317 | $953,078 | $369,745 | $583,333 | $0 | $1,172,744 | $425,296 | $747,447 | $172,877 | $0 | $5,119,714 | $478,824 | $4,640,889 |
| 27 | $1,663,424 | $749,075 | $72,267 | $842,081 | $1,007,403 | $390,820 | $616,583 | $0 | $1,238,814 | $437,421 | $801,393 | $183,249 | $0 | $5,351,255 | $482,908 | $4,868,347 |
| 28 | $1,671,531 | $751,697 | $76,517 | $843,318 | $1,064,825 | $413,097 | $651,728 | $0 | $1,328,865 | $470,487 | $858,379 | $0 | $194,244 | $5,589,015 | $487,288 | $5,101,728 |
| 29 | $1,677,525 | $753,275 | $81,016 | $843,234 | $1,125,520 | $436,644 | $688,877 | $0 | $1,433,543 | $514,036 | $919,507 | $0 | $195,027 | $5,836,376 | $491,985 | $5,344,392 |
| 30 | $1,681,212 | $753,727 | $85,780 | $841,705 | $1,189,675 | $461,532 | $728,143 | $0 | $1,546,305 | $560,855 | $985,450 | $0 | $195,566 | $6,096,985 | $497,022 | $5,599,963 |
| 31 | $1,682,406 | $752,973 | $90,823 | $838,609 | $1,257,486 | $487,840 | $769,647 | $0 | $1,667,651 | $611,072 | $1,056,580 | $0 | $195,836 | $6,371,571 | $502,425 | $5,869,146 |
| 32 | $1,680,931 | $750,940 | $96,164 | $833,826 | $1,329,163 | $515,646 | $813,517 | $0 | $1,798,093 | $664,801 | $1,133,292 | $0 | $195,816 | $6,660,908 | $508,220 | $6,152,688 |
| 33 | $1,676,621 | $747,561 | $101,818 | $827,242 | $1,404,925 | $545,038 | $859,887 | $0 | $1,938,151 | $722,147 | $1,216,004 | $0 | $195,485 | $6,965,821 | $514,434 | $6,451,387 |
| 34 | $1,669,329 | $742,777 | $107,805 | $818,747 | $1,485,006 | $576,105 | $908,901 | $0 | $2,088,355 | $783,196 | $1,305,159 | $0 | $194,822 | $7,287,188 | $521,100 | $6,766,089 |
| 35 | $1,658,920 | $736,537 | $114,144 | $808,238 | $1,569,651 | $608,943 | $960,708 | $0 | $2,249,245 | $848,022 | $1,401,223 | $0 | $193,811 | $7,625,945 | $528,248 | $7,097,696 |
| 36 | $1,645,283 | $728,804 | $120,856 | $795,623 | $1,659,122 | $643,653 | $1,015,468 | $0 | $2,421,366 | $916,678 | $1,504,688 | $0 | $192,435 | $7,983,086 | $535,915 | $7,447,171 |
| 37 | $1,628,256 | $719,475 | $127,962 | $780,819 | $1,753,691 | $680,342 | $1,073,350 | $0 | $2,605,327 | $989,256 | $1,616,071 | $0 | $190,682 | $8,359,653 | $544,137 | $7,815,516 |
| 38 | $1,607,778 | $708,539 | $135,486 | $763,752 | $1,853,652 | $719,121 | $1,134,531 | $0 | $2,801,682 | $1,065,766 | $1,735,916 | $0 | $188,540 | $8,756,777 | $552,956 | $8,203,821 |
| 39 | $1,583,797 | $696,069 | $143,453 | $744,275 | $1,959,310 | $760,111 | $1,199,199 | $0 | $3,011,008 | $1,146,214 | $1,864,794 | $0 | $186,003 | $9,175,655 | $562,414 | $8,613,240 |
| 40 | $1,556,243 | $682,008 | $151,888 | $722,347 | $2,070,991 | $803,437 | $1,267,554 | $0 | $3,233,935 | $1,230,635 | $2,003,300 | $0 | $183,046 | $9,617,543 | $572,558 | $9,044,985 |
| 41 | $1,525,238 | $666,390 | $160,819 | $698,029 | $2,189,037 | $849,233 | $1,339,804 | $0 | $3,470,965 | $1,318,904 | $2,152,061 | $0 | $179,671 | $10,083,828 | $583,437 | $9,500,391 |
| 42 | $1,490,697 | $649,197 | $170,275 | $671,224 | $2,313,812 | $897,639 | $1,416,173 | $0 | $3,722,773 | $1,411,047 | $2,311,725 | $0 | $175,901 | $10,575,926 | $595,105 | $9,980,821 |
| 43 | $1,452,730 | $630,500 | $180,287 | $641,942 | $2,445,700 | $948,805 | $1,496,895 | $0 | $3,989,945 | $1,506,973 | $2,482,973 | $0 | $171,725 | $11,095,374 | $607,619 | $10,487,755 |
| 44 | $1,411,340 | $610,324 | $190,888 | $610,127 | $2,585,104 | $1,002,887 | $1,582,218 | $0 | $4,273,171 | $1,606,661 | $2,666,510 | $0 | $167,156 | $11,643,776 | $621,040 | $11,022,735 |
| 45 | $1,366,787 | $588,841 | $202,112 | $575,834 | $2,732,455 | $1,060,051 | $1,672,404 | $0 | $4,572,997 | $1,709,921 | $2,863,076 | $0 | $162,196 | $12,222,885 | $635,434 | $11,587,451 |
| 46 | $1,319,164 | $566,112 | $213,997 | $539,055 | $2,888,205 | $1,120,474 | $1,767,731 | $0 | $4,890,119 | $1,816,685 | $3,073,434 | $0 | $156,867 | $12,834,519 | $650,872 | $12,183,647 |
| 47 | $1,268,823 | $542,278 | $226,580 | $499,965 | $3,052,833 | $1,184,341 | $1,868,492 | $0 | $5,225,092 | $1,926,712 | $3,298,380 | $0 | $151,181 | $13,480,655 | $667,429 | $12,813,226 |
| 48 | $1,215,888 | $517,388 | $239,903 | $458,597 | $3,226,845 | $1,251,849 | $1,974,996 | $0 | $5,578,662 | $2,039,928 | $3,538,734 | $0 | $145,188 | $14,163,336 | $685,186 | $13,478,149 |
| 49 | $1,160,663 | $491,570 | $254,009 | $415,084 | $3,410,775 | $1,323,204 | $2,087,571 | $0 | $5,951,512 | $2,156,160 | $3,795,352 | $0 | $138,909 | $14,884,751 | $704,231 | $14,180,519 |
| 50 | $1,103,358 | $464,976 | $268,945 | $369,437 | $3,605,189 | $1,398,627 | $2,206,562 | $0 | $6,344,432 | $2,275,310 | $4,069,122 | $0 | $132,387 | $15,647,192 | $724,657 | $14,922,535 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | Foreign WHT | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $820 | $264 | $1,046 | $2,922 | $0 | 55.18% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $17,811 | $933 | $541 | $2,140 | $3,396 | $0 | 53.28% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $1,045 | $833 | $3,285 | $3,916 | $0 | 53.43% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,165 | $1,153 | $4,482 | $4,491 | $0 | 54.18% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,296 | $1,493 | $5,734 | $5,106 | $0 | 54.86% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $13,473 | $1,434 | $1,835 | $7,043 | $5,777 | $0 | 55.72% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $9,508 | $1,581 | $2,215 | $8,413 | $6,570 | $0 | 57.41% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $12,920 | $1,756 | $2,636 | $9,846 | $7,389 | $0 | 58.57% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $13,032 | $1,952 | $3,091 | $11,344 | $8,260 | $0 | 59.60% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $2,151 | $3,573 | $12,912 | $9,186 | $0 | 60.54% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $2,335 | $3,948 | $14,551 | $10,169 | $0 | 61.39% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $2,529 | $4,324 | $16,266 | $11,210 | $0 | 62.19% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $2,734 | $4,689 | $18,059 | $12,313 | $0 | 62.94% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $2,950 | $5,002 | $19,935 | $13,480 | $0 | 63.64% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $3,153 | $0 | $21,897 | $14,832 | $0 | 64.85% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $3,348 | $0 | $23,026 | $15,520 | $0 | 65.39% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $3,544 | $0 | $23,026 | $15,344 | $0 | 65.39% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $3,604 | $0 | $23,026 | $15,159 | $0 | 65.39% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $3,668 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $3,735 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $3,841 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $3,954 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $4,107 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $4,270 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $4,442 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $4,623 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $4,815 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $5,018 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $5,200 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $5,390 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $5,586 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $5,791 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $6,005 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $6,227 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $6,458 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $6,700 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $6,952 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $7,215 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $7,490 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $7,778 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $8,080 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $8,397 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $8,730 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $9,080 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $9,449 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $9,838 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $10,248 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $10,681 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $11,140 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $11,625 | $0 | $23,026 | $15,056 | $0 | 65.39% | $0 |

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
