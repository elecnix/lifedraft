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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $10,449,259 |
| Fill Registered Room No No | $7,127,111 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $10,449,259 | $0 | Fill Registered Room |
| No | No | $0 | $7,127,111 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $10,449,259 | $12,761,101 | $13,485,758 | $724,657 |  |
| 2 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $10,361,498 | $12,652,935 | $13,377,592 | $724,657 |  |
| 3 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $10,281,634 | $12,573,744 | $13,298,401 | $724,657 |  |
| 4 | readvance_priority | 80.0% | $9,976,504 | $12,952,478 | $13,677,135 | $724,657 |  |
| 5 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $9,976,504 | $12,952,478 | $13,677,135 | $724,657 |  |
| 6 | smith_deduct_later | 80.0% | $9,974,542 | $12,908,895 | $13,633,551 | $724,657 |  |
| 7 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,836,951 | $11,995,810 | $12,742,373 | $746,563 |  |
| 8 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,776,886 | $11,894,499 | $12,641,062 | $746,563 |  |
| 9 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,684,960 | $11,825,507 | $12,572,070 | $746,563 |  |
| 10 | readvance_priority | 80.0% | $9,382,608 | $12,207,449 | $12,954,012 | $746,563 |  |
| 11 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $9,382,608 | $12,207,449 | $12,954,012 | $746,563 |  |
| 12 | smith_deduct_later | 80.0% | $9,304,109 | $12,078,148 | $12,824,711 | $746,563 |  |
| 13 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,108,655 | $11,227,583 | $11,974,146 | $746,563 |  |
| 14 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,068,394 | $11,149,722 | $11,896,285 | $746,563 |  |
| 15 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $8,966,222 | $11,067,672 | $11,814,235 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $31,898 | $174,475 | $144,569 | $29,906 | $40,280 | $0 | $920,068 | $529,642 | $390,425 |
| 2 | $514,507 | $290,795 | $70,026 | $153,686 | $124,085 | $27,408 | $96,677 | $35,610 | $217,313 | $178,601 | $38,712 | $42,697 | $0 | $1,047,317 | $526,588 | $520,729 |
| 3 | $561,627 | $313,847 | $76,128 | $171,652 | $145,866 | $36,324 | $109,542 | $39,468 | $245,674 | $196,405 | $49,269 | $45,259 | $0 | $1,176,321 | $523,322 | $652,998 |
| 4 | $608,374 | $337,145 | $82,219 | $189,011 | $166,001 | $45,851 | $120,150 | $43,237 | $269,223 | $208,197 | $61,026 | $47,974 | $0 | $1,302,516 | $520,000 | $782,516 |
| 5 | $657,943 | $361,838 | $88,677 | $207,428 | $187,346 | $56,068 | $131,278 | $47,240 | $294,083 | $220,214 | $73,868 | $50,853 | $0 | $1,437,040 | $520,000 | $917,040 |
| 6 | $710,989 | $388,009 | $95,522 | $227,457 | $210,091 | $67,016 | $143,075 | $37,556 | $321,462 | $233,555 | $87,907 | $53,904 | $0 | $1,568,223 | $520,000 | $1,048,223 |
| 7 | $758,846 | $412,887 | $101,827 | $244,132 | $227,135 | $74,532 | $152,603 | $26,539 | $343,539 | $240,630 | $102,909 | $57,138 | $0 | $1,685,041 | $520,000 | $1,165,041 |
| 8 | $816,827 | $442,113 | $107,814 | $266,900 | $251,675 | $87,080 | $164,595 | $14,066 | $374,920 | $255,642 | $119,278 | $60,566 | $0 | $1,830,758 | $520,000 | $1,310,758 |
| 9 | $878,292 | $473,085 | $114,154 | $291,053 | $277,678 | $100,389 | $177,288 | $0 | $408,055 | $270,961 | $137,094 | $64,200 | $0 | $1,985,213 | $520,000 | $1,465,213 |
| 10 | $943,446 | $505,907 | $120,866 | $316,673 | $305,228 | $114,504 | $190,724 | $0 | $443,039 | $286,603 | $156,437 | $68,052 | $0 | $2,164,704 | $520,000 | $1,644,704 |
| 11 | $1,012,509 | $540,687 | $127,973 | $343,849 | $334,416 | $129,472 | $204,945 | $0 | $479,974 | $302,582 | $177,392 | $72,135 | $0 | $2,355,843 | $520,000 | $1,835,843 |
| 12 | $1,085,711 | $577,541 | $135,498 | $372,673 | $365,299 | $145,304 | $219,995 | $0 | $518,965 | $318,915 | $200,050 | $76,463 | $0 | $2,559,313 | $520,000 | $2,039,313 |
| 13 | $1,163,299 | $616,592 | $143,465 | $403,242 | $397,878 | $161,954 | $235,924 | $0 | $560,124 | $335,619 | $224,505 | $81,051 | $0 | $2,775,775 | $520,000 | $2,255,775 |
| 14 | $1,245,530 | $657,969 | $151,901 | $435,660 | $432,334 | $179,554 | $252,780 | $0 | $603,937 | $353,080 | $250,857 | $85,914 | $0 | $3,006,808 | $520,000 | $2,486,808 |
| 15 | $1,321,276 | $696,482 | $160,832 | $463,962 | $459,995 | $191,756 | $268,240 | $0 | $642,151 | $363,332 | $278,818 | $91,069 | $0 | $3,176,653 | $520,000 | $2,656,653 |
| 16 | $1,403,317 | $739,046 | $170,289 | $493,982 | $489,294 | $204,692 | $284,602 | $0 | $682,603 | $374,061 | $308,542 | $96,533 | $0 | $3,358,729 | $518,084 | $2,840,646 |
| 17 | $1,364,718 | $707,898 | $133,792 | $523,028 | $517,184 | $216,360 | $300,824 | $0 | $690,905 | $350,964 | $339,941 | $102,325 | $0 | $3,400,972 | $493,692 | $2,907,280 |
| 18 | $1,323,849 | $673,426 | $96,641 | $553,782 | $546,663 | $228,692 | $317,971 | $0 | $684,643 | $312,920 | $371,723 | $108,465 | $0 | $3,430,516 | $454,675 | $2,975,841 |
| 19 | $1,280,577 | $635,405 | $58,827 | $586,344 | $577,823 | $241,728 | $336,095 | $0 | $723,184 | $319,967 | $403,217 | $114,973 | $0 | $3,506,831 | $457,008 | $3,049,823 |
| 20 | $1,264,407 | $602,505 | $41,081 | $620,821 | $610,759 | $255,506 | $355,253 | $0 | $763,898 | $327,415 | $436,483 | $121,871 | $0 | $3,617,042 | $459,509 | $3,157,533 |
| 21 | $1,247,285 | $566,086 | $23,874 | $657,325 | $645,572 | $270,070 | $375,502 | $0 | $806,909 | $335,287 | $471,622 | $129,183 | $0 | $3,733,483 | $462,193 | $3,271,291 |
| 22 | $1,258,181 | $536,927 | $25,277 | $695,976 | $682,370 | $285,464 | $396,906 | $0 | $852,346 | $343,605 | $508,740 | $136,934 | $0 | $3,885,530 | $465,070 | $3,420,459 |
| 23 | $1,269,717 | $506,054 | $26,764 | $736,900 | $721,265 | $301,736 | $419,529 | $0 | $900,345 | $352,397 | $547,948 | $145,150 | $0 | $4,046,237 | $468,157 | $3,578,080 |
| 24 | $1,281,932 | $473,365 | $28,337 | $780,229 | $762,377 | $318,935 | $443,443 | $0 | $951,051 | $361,687 | $589,364 | $153,860 | $0 | $4,216,097 | $471,467 | $3,744,631 |
| 25 | $1,294,865 | $438,754 | $30,004 | $826,107 | $805,833 | $337,114 | $468,719 | $0 | $1,004,618 | $371,505 | $633,112 | $163,091 | $0 | $4,395,634 | $475,017 | $3,920,617 |
| 26 | $1,308,558 | $402,108 | $31,768 | $874,682 | $851,765 | $356,329 | $495,436 | $0 | $1,061,205 | $381,881 | $679,325 | $172,877 | $0 | $4,585,397 | $478,824 | $4,106,573 |
| 27 | $1,323,056 | $363,307 | $33,636 | $926,113 | $900,316 | $376,640 | $523,676 | $0 | $1,120,984 | $392,844 | $728,140 | $183,249 | $0 | $4,785,971 | $482,908 | $4,303,063 |
| 28 | $1,330,086 | $364,579 | $35,614 | $929,894 | $951,634 | $398,109 | $553,525 | $0 | $1,190,319 | $410,613 | $779,705 | $0 | $183,249 | $4,984,837 | $487,288 | $4,497,549 |
| 29 | $1,335,487 | $365,345 | $37,708 | $932,434 | $1,005,877 | $420,801 | $585,076 | $0 | $1,265,082 | $430,622 | $834,460 | $0 | $183,988 | $5,195,194 | $491,985 | $4,703,209 |
| 30 | $1,339,101 | $365,564 | $39,925 | $933,612 | $1,063,212 | $444,786 | $618,425 | $0 | $1,345,624 | $452,971 | $892,654 | $0 | $184,496 | $5,416,661 | $497,022 | $4,919,639 |
| 31 | $1,340,780 | $365,198 | $42,273 | $933,309 | $1,123,815 | $470,139 | $653,676 | $0 | $1,432,306 | $477,754 | $954,553 | $0 | $184,751 | $5,649,844 | $502,425 | $5,147,418 |
| 32 | $1,340,379 | $364,212 | $44,758 | $931,409 | $1,187,872 | $496,937 | $690,935 | $0 | $1,525,496 | $505,058 | $1,020,439 | $0 | $184,732 | $5,895,385 | $508,220 | $5,387,166 |
| 33 | $1,337,764 | $362,573 | $47,390 | $927,801 | $1,255,581 | $525,263 | $730,318 | $0 | $1,625,570 | $534,959 | $1,090,611 | $0 | $184,419 | $6,153,974 | $514,434 | $5,639,540 |
| 34 | $1,332,811 | $360,253 | $50,177 | $922,382 | $1,327,149 | $555,202 | $771,946 | $0 | $1,732,912 | $567,525 | $1,165,388 | $0 | $183,795 | $6,426,343 | $521,100 | $5,905,243 |
| 35 | $1,325,408 | $357,227 | $53,127 | $915,055 | $1,402,796 | $586,849 | $815,947 | $0 | $1,847,912 | $602,811 | $1,245,102 | $0 | $182,841 | $6,713,275 | $528,248 | $6,185,027 |
| 36 | $1,315,461 | $353,476 | $56,251 | $905,734 | $1,482,756 | $620,299 | $862,456 | $0 | $1,970,966 | $640,860 | $1,330,106 | $0 | $181,543 | $7,015,605 | $535,915 | $6,479,690 |
| 37 | $1,302,856 | $348,951 | $59,558 | $894,346 | $1,567,273 | $655,657 | $911,616 | $0 | $2,102,501 | $681,731 | $1,420,770 | $0 | $179,889 | $7,334,215 | $544,137 | $6,790,078 |
| 38 | $1,287,536 | $343,647 | $63,060 | $880,828 | $1,656,608 | $693,029 | $963,579 | $0 | $2,242,921 | $725,436 | $1,517,485 | $0 | $177,868 | $7,670,058 | $552,956 | $7,117,101 |
| 39 | $1,269,406 | $337,599 | $66,768 | $865,038 | $1,751,034 | $732,532 | $1,018,503 | $0 | $2,392,681 | $772,021 | $1,620,659 | $0 | $175,474 | $8,024,132 | $562,414 | $7,461,718 |
| 40 | $1,248,423 | $330,779 | $70,694 | $846,949 | $1,850,843 | $774,286 | $1,076,557 | $0 | $2,552,215 | $821,492 | $1,730,723 | $0 | $172,685 | $8,397,494 | $572,558 | $7,824,936 |
| 41 | $1,224,697 | $323,205 | $74,851 | $826,642 | $1,956,341 | $818,420 | $1,137,921 | $0 | $2,721,868 | $873,743 | $1,848,125 | $0 | $169,501 | $8,791,324 | $583,437 | $8,207,887 |
| 42 | $1,198,149 | $314,866 | $79,252 | $804,030 | $2,067,853 | $865,070 | $1,202,782 | $0 | $2,902,152 | $928,821 | $1,973,331 | $0 | $165,944 | $9,206,841 | $595,105 | $8,611,735 |
| 43 | $1,168,853 | $305,798 | $83,912 | $779,143 | $2,185,720 | $914,379 | $1,271,341 | $0 | $3,093,485 | $986,656 | $2,106,830 | $0 | $162,004 | $9,645,338 | $607,619 | $9,037,719 |
| 44 | $1,136,801 | $296,012 | $88,846 | $751,942 | $2,310,306 | $966,499 | $1,343,808 | $0 | $3,296,379 | $1,047,249 | $2,249,130 | $0 | $157,695 | $10,108,185 | $621,040 | $9,487,144 |
| 45 | $1,102,167 | $285,593 | $94,071 | $722,503 | $2,441,994 | $1,021,589 | $1,420,405 | $0 | $3,511,235 | $1,110,472 | $2,400,763 | $0 | $153,015 | $10,596,860 | $635,434 | $9,961,426 |
| 46 | $1,065,012 | $274,569 | $99,602 | $690,842 | $2,581,187 | $1,079,820 | $1,501,368 | $0 | $3,738,505 | $1,176,225 | $2,562,280 | $0 | $147,988 | $11,112,856 | $650,872 | $10,461,984 |
| 47 | $1,025,629 | $263,009 | $105,459 | $657,161 | $2,728,315 | $1,141,369 | $1,586,946 | $0 | $3,978,601 | $1,244,349 | $2,734,251 | $0 | $142,623 | $11,657,895 | $667,429 | $10,990,466 |
| 48 | $984,120 | $250,937 | $111,659 | $621,523 | $2,883,829 | $1,206,428 | $1,677,401 | $0 | $4,232,101 | $1,314,834 | $2,917,267 | $0 | $136,970 | $12,233,773 | $685,186 | $11,548,587 |
| 49 | $940,731 | $238,416 | $118,225 | $584,091 | $3,048,207 | $1,275,194 | $1,773,013 | $0 | $4,499,533 | $1,387,589 | $3,111,944 | $0 | $131,047 | $12,842,409 | $704,231 | $12,138,178 |
| 50 | $895,597 | $225,517 | $125,177 | $544,903 | $3,221,955 | $1,347,880 | $1,874,075 | $0 | $4,781,486 | $1,462,564 | $3,318,922 | $0 | $124,893 | $13,485,758 | $724,657 | $12,761,101 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $237 | $1,046 | $2,863 | $0 | 49.51% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $19,225 | $540 | $2,140 | $3,393 | $0 | 53.17% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $10,718 | $872 | $3,285 | $3,998 | $0 | 55.91% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $5,374 | $1,237 | $4,482 | $4,670 | $0 | 58.17% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $5,402 | $1,632 | $5,734 | $5,399 | $0 | 59.99% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $5,551 | $2,026 | $7,043 | $6,191 | $0 | 61.60% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $2,323 | $2,447 | $8,413 | $7,077 | $0 | 63.44% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $5,006 | $2,920 | $9,846 | $8,010 | $0 | 64.88% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $5,034 | $3,430 | $11,344 | $9,002 | $0 | 66.14% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $5,062 | $3,952 | $12,912 | $10,053 | $0 | 67.25% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $5,091 | $4,361 | $14,551 | $11,165 | $0 | 68.24% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $5,084 | $4,790 | $16,266 | $12,341 | $0 | 69.14% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $4,979 | $5,151 | $18,059 | $13,582 | $0 | 69.96% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $4,960 | $5,514 | $19,935 | $14,891 | $0 | 70.72% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $916 | $0 | $21,897 | $16,351 | $0 | 71.78% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $934 | $0 | $23,026 | $17,107 | $0 | 72.28% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,930 | $0 | 72.28% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,746 | $0 | 72.28% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $15,479 | $1,164 | 72.28% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,352 | $1,454 | 72.28% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $17,275 | $822 | 72.28% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $17,465 | $0 | 72.28% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,643 | $0 | 72.28% | $0 |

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
