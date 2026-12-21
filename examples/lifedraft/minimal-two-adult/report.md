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
- A beneficiary who predates the projection starts with NO modelled CESG room history: room is accrued from the projection start (or birth, if later) and grants received are counted only from modelled years, so accumulated room from before the horizon -- and the grants already paid -- are invisible. The contribution ceiling and the per-beneficiary split (issue #534) are computed from the room this model can see, so a family with pre-horizon room can fund less catch-up here than it really can; and a lifetime cap that should already be partly used reads as untouched -> RESP grant entitlement (CESG) credited inside the projection, and the RESP contribution ceiling derived from it [understates] (#534)
  - child_a: born 2010, so grant room accrued before the projection start is not modelled
  - child_b: born 2013, so grant room accrued before the projection start is not modelled
- Declared RRSP contributions exceeded the contributor's room and the engine REFUSED the excess: the money booked $0 -- it entered no account, spilled nowhere, and stayed in no cash line. The output shows a plan whose contributions were not all made -> any plan or ranking that assumes the declared RRSP contributions were made; the household's real-world contribution would either sit unsheltered or trigger the CRA's 1%-per-month excess-contribution tax (T1-OVP) [unknown] (#170)
  - first refused contribution in year 1
  - $16,852 of declared OWN RRSP contributions were refused (above the contributor's room)
  - $0 of declared SPOUSAL RRSP contributions were refused (the contributor's pool was exhausted)
  - $4,306 of contributions declared to the SPOUSE'S OWN RRSP were refused (above the spouse's own room)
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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $10,618,103 |
| Fill Registered Room No No | $7,230,605 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $10,618,103 | $0 | Fill Registered Room |
| No | No | $0 | $7,230,605 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,618,103 | $12,926,210 | $13,650,867 | $724,657 |  |
| 2 | smith_deduct_later + Non-registered-first (realize taxable investments first) | 80.0% | $10,497,152 | $12,758,393 | $13,483,050 | $724,657 |  |
| 3 | smith_deduct_later + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,463,422 | $12,752,979 | $13,477,635 | $724,657 |  |
| 4 | smith_deduct_later | 80.0% | $10,104,931 | $13,070,402 | $13,795,058 | $724,657 |  |
| 5 | smith_deduct_later + TFSA-first (spend tax-free, preserve registered) | 80.0% | $10,104,931 | $13,070,402 | $13,795,058 | $724,657 |  |
| 6 | readvance_priority | 80.0% | $10,067,545 | $13,064,631 | $13,789,288 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,927,935 | $12,108,112 | $12,854,675 | $746,563 |  |
| 8 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,862,153 | $12,000,960 | $12,747,523 | $746,563 |  |
| 9 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,775,937 | $11,937,803 | $12,684,366 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $9,473,560 | $12,319,717 | $13,066,280 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $9,473,560 | $12,319,717 | $13,066,280 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $9,428,610 | $12,231,890 | $12,978,453 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,200,940 | $11,341,690 | $12,088,253 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,153,433 | $11,254,436 | $12,000,999 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,058,504 | $11,181,777 | $11,928,340 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: smith_deduct_later + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $27,825 | $178,048 | $147,985 | $30,062 | $40,280 | $0 | $919,567 | $529,642 | $389,925 |
| 2 | $522,278 | $299,083 | $72,789 | $150,405 | $124,085 | $27,408 | $96,677 | $31,217 | $212,341 | $173,641 | $38,700 | $42,697 | $0 | $1,045,723 | $526,588 | $519,135 |
| 3 | $574,815 | $328,575 | $81,038 | $165,202 | $145,866 | $36,324 | $109,542 | $36,189 | $239,667 | $190,940 | $48,726 | $45,259 | $0 | $1,180,223 | $523,322 | $656,901 |
| 4 | $626,375 | $357,583 | $89,032 | $179,760 | $168,842 | $45,851 | $122,991 | $40,947 | $257,273 | $197,312 | $59,961 | $47,974 | $0 | $1,309,118 | $520,000 | $789,118 |
| 5 | $681,059 | $388,347 | $97,513 | $195,199 | $192,325 | $56,068 | $136,258 | $46,146 | $275,844 | $203,837 | $72,007 | $50,853 | $0 | $1,445,804 | $520,000 | $925,804 |
| 6 | $740,033 | $420,972 | $106,510 | $212,551 | $217,504 | $67,016 | $150,488 | $36,686 | $297,705 | $212,696 | $85,008 | $53,904 | $0 | $1,580,054 | $520,000 | $1,060,054 |
| 7 | $791,523 | $449,851 | $114,148 | $227,524 | $235,877 | $75,438 | $160,439 | $25,925 | $316,599 | $217,765 | $98,834 | $57,138 | $0 | $1,698,905 | $520,000 | $1,178,905 |
| 8 | $854,890 | $486,199 | $120,860 | $247,830 | $262,545 | $89,668 | $172,877 | $13,740 | $343,089 | $229,275 | $113,813 | $60,566 | $0 | $1,847,534 | $520,000 | $1,327,534 |
| 9 | $922,076 | $524,740 | $127,967 | $269,369 | $290,806 | $104,330 | $186,476 | $0 | $371,051 | $241,038 | $130,013 | $64,200 | $0 | $2,005,122 | $520,000 | $1,485,122 |
| 10 | $993,308 | $565,603 | $135,491 | $292,214 | $320,753 | $118,658 | $202,095 | $0 | $400,567 | $253,065 | $147,502 | $68,052 | $0 | $2,187,618 | $520,000 | $1,667,618 |
| 11 | $1,068,825 | $608,926 | $143,458 | $316,441 | $352,361 | $133,968 | $218,393 | $0 | $431,720 | $265,369 | $166,351 | $72,135 | $0 | $2,381,849 | $520,000 | $1,861,849 |
| 12 | $1,148,882 | $654,854 | $151,893 | $342,135 | $385,714 | $150,319 | $235,396 | $0 | $464,598 | $277,963 | $186,635 | $76,463 | $0 | $2,588,532 | $520,000 | $2,068,532 |
| 13 | $1,233,748 | $703,543 | $160,825 | $369,381 | $420,913 | $167,773 | $253,139 | $0 | $499,297 | $290,862 | $208,434 | $81,051 | $0 | $2,808,432 | $520,000 | $2,288,432 |
| 14 | $1,323,707 | $755,155 | $170,281 | $398,271 | $458,109 | $186,398 | $271,711 | $0 | $536,240 | $304,408 | $231,832 | $85,914 | $0 | $3,043,063 | $520,000 | $2,523,063 |
| 15 | $1,405,156 | $800,961 | $180,294 | $423,901 | $487,078 | $198,828 | $288,250 | $0 | $569,532 | $312,901 | $256,632 | $91,069 | $0 | $3,214,997 | $520,000 | $2,694,997 |
| 16 | $1,493,256 | $851,280 | $190,895 | $451,082 | $517,755 | $212,003 | $305,752 | $0 | $604,764 | $321,798 | $282,966 | $96,533 | $0 | $3,399,291 | $518,084 | $2,881,207 |
| 17 | $1,459,946 | $826,731 | $155,609 | $477,605 | $547,267 | $224,087 | $323,180 | $0 | $608,613 | $297,828 | $310,785 | $102,325 | $0 | $3,443,991 | $493,692 | $2,950,300 |
| 18 | $1,424,676 | $799,247 | $119,741 | $505,688 | $578,461 | $236,860 | $341,601 | $0 | $597,600 | $258,819 | $338,781 | $108,465 | $0 | $3,476,098 | $454,675 | $3,021,423 |
| 19 | $1,387,333 | $768,624 | $83,286 | $535,423 | $611,434 | $250,361 | $361,073 | $0 | $631,231 | $264,960 | $366,271 | $114,973 | $0 | $3,555,245 | $457,008 | $3,098,237 |
| 20 | $1,377,440 | $743,557 | $66,977 | $566,906 | $646,285 | $264,631 | $381,654 | $0 | $666,758 | $271,451 | $395,307 | $121,871 | $0 | $3,668,462 | $459,509 | $3,208,953 |
| 21 | $1,366,965 | $715,432 | $51,293 | $600,240 | $683,124 | $279,715 | $403,408 | $0 | $704,290 | $278,312 | $425,978 | $129,183 | $0 | $3,788,095 | $462,193 | $3,325,903 |
| 22 | $1,384,898 | $695,055 | $54,309 | $635,534 | $722,062 | $295,659 | $426,402 | $0 | $743,938 | $285,563 | $458,375 | $136,934 | $0 | $3,943,531 | $465,070 | $3,478,461 |
| 23 | $1,403,885 | $673,480 | $57,502 | $672,903 | $763,219 | $312,512 | $450,707 | $0 | $785,823 | $293,226 | $492,597 | $145,150 | $0 | $4,107,837 | $468,157 | $3,639,680 |
| 24 | $1,423,989 | $650,635 | $60,884 | $712,470 | $806,723 | $330,325 | $476,398 | $0 | $830,070 | $301,325 | $528,744 | $153,860 | $0 | $4,281,518 | $471,467 | $3,810,051 |
| 25 | $1,445,275 | $626,448 | $64,464 | $754,363 | $852,706 | $349,153 | $503,552 | $0 | $876,812 | $309,884 | $566,928 | $163,091 | $0 | $4,465,111 | $475,017 | $3,990,094 |
| 26 | $1,467,812 | $600,838 | $68,254 | $798,720 | $901,310 | $369,055 | $532,255 | $0 | $926,191 | $318,930 | $607,261 | $172,877 | $0 | $4,659,182 | $478,824 | $4,180,358 |
| 27 | $1,491,675 | $573,723 | $72,267 | $845,684 | $952,685 | $390,091 | $562,593 | $0 | $978,355 | $328,489 | $649,866 | $183,249 | $0 | $4,864,328 | $482,908 | $4,381,420 |
| 28 | $1,499,190 | $575,731 | $76,517 | $846,943 | $1,006,988 | $412,327 | $594,661 | $0 | $1,046,651 | $351,780 | $694,870 | $0 | $183,249 | $5,065,627 | $487,288 | $4,578,339 |
| 29 | $1,504,832 | $576,940 | $81,016 | $846,876 | $1,064,386 | $435,829 | $628,557 | $0 | $1,120,520 | $377,504 | $743,016 | $0 | $183,988 | $5,278,487 | $491,985 | $4,786,502 |
| 30 | $1,508,426 | $577,286 | $85,780 | $845,360 | $1,125,056 | $460,671 | $664,385 | $0 | $1,200,324 | $405,764 | $794,560 | $0 | $184,496 | $5,502,529 | $497,022 | $5,005,507 |
| 31 | $1,509,804 | $576,709 | $90,823 | $842,272 | $1,189,184 | $486,930 | $702,254 | $0 | $1,286,432 | $436,657 | $849,775 | $0 | $184,751 | $5,738,362 | $502,425 | $5,235,937 |
| 32 | $1,508,807 | $575,152 | $96,164 | $837,491 | $1,256,968 | $514,685 | $742,283 | $0 | $1,379,223 | $470,272 | $908,951 | $0 | $184,732 | $5,986,635 | $508,220 | $5,478,415 |
| 33 | $1,505,285 | $572,563 | $101,818 | $830,903 | $1,328,615 | $544,022 | $784,593 | $0 | $1,479,080 | $506,685 | $972,395 | $0 | $184,419 | $6,248,038 | $514,434 | $5,733,604 |
| 34 | $1,499,102 | $568,899 | $107,805 | $822,398 | $1,404,346 | $575,031 | $829,315 | $0 | $1,586,393 | $545,960 | $1,040,433 | $0 | $183,795 | $6,523,312 | $521,100 | $6,002,212 |
| 35 | $1,490,137 | $564,120 | $114,144 | $811,873 | $1,484,394 | $607,808 | $876,586 | $0 | $1,701,555 | $588,149 | $1,113,407 | $0 | $182,841 | $6,813,244 | $528,248 | $6,284,996 |
| 36 | $1,478,288 | $558,197 | $120,856 | $799,235 | $1,569,004 | $642,453 | $926,551 | $0 | $1,824,966 | $633,288 | $1,191,678 | $0 | $181,543 | $7,118,680 | $535,915 | $6,582,765 |
| 37 | $1,463,414 | $551,052 | $127,962 | $784,400 | $1,658,437 | $679,073 | $979,365 | $0 | $1,957,066 | $681,440 | $1,275,627 | $0 | $179,889 | $7,440,503 | $544,137 | $6,896,366 |
| 38 | $1,445,458 | $542,676 | $135,486 | $767,296 | $1,752,968 | $717,780 | $1,035,188 | $0 | $2,098,258 | $732,606 | $1,365,652 | $0 | $177,868 | $7,779,678 | $552,956 | $7,226,721 |
| 39 | $1,424,351 | $533,125 | $143,453 | $747,773 | $1,852,887 | $758,693 | $1,094,194 | $0 | $2,248,971 | $786,799 | $1,462,172 | $0 | $175,474 | $8,137,221 | $562,414 | $7,574,806 |
| 40 | $1,400,036 | $522,356 | $151,888 | $725,792 | $1,958,502 | $801,939 | $1,156,563 | $0 | $2,409,646 | $844,022 | $1,565,624 | $0 | $172,685 | $8,514,197 | $572,558 | $7,941,639 |
| 41 | $1,372,626 | $510,394 | $160,819 | $701,414 | $2,070,137 | $847,649 | $1,222,487 | $0 | $2,580,620 | $904,153 | $1,676,468 | $0 | $169,501 | $8,911,801 | $583,437 | $8,328,364 |
| 42 | $1,342,041 | $497,226 | $170,275 | $674,540 | $2,188,134 | $895,965 | $1,292,169 | $0 | $2,762,401 | $967,225 | $1,795,176 | $0 | $165,944 | $9,331,264 | $595,105 | $8,736,159 |
| 43 | $1,308,375 | $482,906 | $180,287 | $645,182 | $2,312,858 | $947,035 | $1,365,823 | $0 | $2,955,388 | $1,033,141 | $1,922,247 | $0 | $162,004 | $9,773,900 | $607,619 | $9,166,281 |
| 44 | $1,271,625 | $467,453 | $190,888 | $613,284 | $2,444,691 | $1,001,016 | $1,443,675 | $0 | $3,160,080 | $1,101,885 | $2,058,195 | $0 | $157,695 | $10,241,094 | $621,040 | $9,620,054 |
| 45 | $1,232,010 | $450,998 | $202,112 | $578,899 | $2,584,038 | $1,058,074 | $1,525,964 | $0 | $3,376,840 | $1,173,282 | $2,203,558 | $0 | $153,015 | $10,734,354 | $635,434 | $10,098,919 |
| 46 | $1,189,609 | $433,590 | $213,997 | $542,023 | $2,731,328 | $1,118,384 | $1,612,944 | $0 | $3,606,166 | $1,247,273 | $2,358,893 | $0 | $147,988 | $11,255,256 | $650,872 | $10,604,384 |
| 47 | $1,144,743 | $415,336 | $226,580 | $502,828 | $2,887,014 | $1,182,132 | $1,704,882 | $0 | $3,848,406 | $1,323,630 | $2,524,777 | $0 | $142,623 | $11,805,514 | $667,429 | $11,138,085 |
| 48 | $1,097,524 | $396,272 | $239,903 | $461,350 | $3,051,574 | $1,249,514 | $1,802,060 | $0 | $4,104,098 | $1,402,294 | $2,701,803 | $0 | $136,970 | $12,386,919 | $685,186 | $11,701,732 |
| 49 | $1,048,228 | $376,498 | $254,009 | $417,721 | $3,225,514 | $1,320,736 | $1,904,778 | $0 | $4,373,691 | $1,483,099 | $2,890,592 | $0 | $131,047 | $13,001,370 | $704,231 | $12,297,139 |
| 50 | $997,027 | $356,129 | $268,945 | $371,953 | $3,409,368 | $1,396,018 | $2,013,350 | $0 | $4,657,752 | $1,565,970 | $3,091,782 | $0 | $124,893 | $13,650,867 | $724,657 | $12,926,210 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $241 | $1,046 | $3,205 | $0 | 50.49% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $18,106 | $508 | $2,140 | $3,645 | $0 | 50.05% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $16,857 | $791 | $3,285 | $4,134 | $0 | 50.77% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $8,215 | $1,104 | $4,482 | $4,681 | $0 | 51.91% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $7,378 | $1,440 | $5,734 | $5,271 | $0 | 52.90% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $7,700 | $1,778 | $7,043 | $5,919 | $0 | 54.02% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $3,229 | $2,157 | $8,413 | $6,689 | $0 | 55.90% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $6,636 | $2,576 | $9,846 | $7,488 | $0 | 57.25% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $6,673 | $3,030 | $11,344 | $8,340 | $0 | 58.43% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $6,711 | $3,511 | $12,912 | $9,246 | $0 | 59.49% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $6,626 | $3,887 | $14,551 | $10,208 | $0 | 60.46% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $6,531 | $4,265 | $16,266 | $11,228 | $0 | 61.34% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $6,435 | $4,632 | $18,059 | $12,309 | $0 | 62.17% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $6,386 | $4,948 | $19,935 | $13,453 | $0 | 62.94% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $754 | $0 | $21,897 | $14,781 | $0 | 64.21% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $769 | $0 | $23,026 | $15,445 | $0 | 64.77% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $15,243 | $0 | 64.77% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $15,033 | $0 | 64.77% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $14,915 | $0 | 64.77% | $0 |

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
