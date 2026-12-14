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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $9,562,648 |
| Fill Registered Room No No | $6,036,206 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $9,562,648 | $0 | Fill Registered Room |
| No | No | $0 | $6,036,206 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,562,648 | $11,693,911 | $12,418,568 | $724,657 |  |
| 2 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,479,740 | $11,577,805 | $12,302,462 | $724,657 |  |
| 3 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $9,395,049 | $11,506,582 | $12,231,239 | $724,657 |  |
| 4 | readvance_priority | 80.0% | $9,147,662 | $11,841,027 | $12,565,683 | $724,657 |  |
| 5 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $9,147,662 | $11,841,027 | $12,565,683 | $724,657 |  |
| 6 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $9,075,692 | $11,131,649 | $11,878,212 | $746,563 |  |
| 7 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $9,019,940 | $11,035,752 | $11,782,316 | $746,563 |  |
| 8 | smith_deduct_later | 80.0% | $8,965,223 | $11,588,406 | $12,313,062 | $724,657 |  |
| 9 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $8,923,703 | $10,961,348 | $11,707,911 | $746,563 |  |
| 10 | readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA) | 80.0% | $8,756,009 | $10,817,784 | $11,564,347 | $746,563 |  |
| 11 | readvance_priority + Non-registered-first (realize taxable investments first) | 80.0% | $8,717,897 | $10,742,679 | $11,489,242 | $746,563 |  |
| 12 | readvance_priority | 80.0% | $8,683,451 | $11,290,236 | $12,036,799 | $746,563 |  |
| 13 | readvance_priority + TFSA-first (spend tax-free, preserve registered) | 80.0% | $8,683,451 | $11,290,236 | $12,036,799 | $746,563 |  |
| 14 | readvance_priority + RRSP-meltdown (spend registered first, preserve TFSA) | 80.0% | $8,613,576 | $10,657,872 | $11,404,435 | $746,563 |  |
| 15 | smith_deduct_later | 80.0% | $8,519,233 | $11,067,036 | $11,813,599 | $746,563 |  |

## Year-by-Year Breakdown — #1 Scenario: readvance_priority + Bracket-filling (draw registered up to a target bracket, then TFSA)

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $27,264 | $166,083 | $135,832 | $30,251 | $40,280 | $0 | $907,041 | $529,642 | $377,399 |
| 2 | $514,507 | $290,795 | $70,026 | $153,686 | $120,523 | $25,627 | $94,896 | $30,833 | $192,810 | $154,139 | $38,671 | $42,697 | $0 | $1,014,475 | $526,588 | $487,887 |
| 3 | $561,627 | $313,847 | $76,128 | $171,652 | $135,316 | $31,049 | $104,267 | $34,273 | $215,929 | $167,829 | $48,101 | $45,259 | $0 | $1,130,832 | $523,322 | $607,510 |
| 4 | $608,374 | $337,145 | $82,219 | $189,011 | $149,477 | $36,043 | $113,434 | $37,730 | $237,891 | $179,402 | $58,489 | $47,974 | $0 | $1,249,154 | $520,000 | $729,154 |
| 5 | $657,943 | $361,838 | $88,677 | $207,428 | $164,478 | $41,338 | $123,140 | $41,402 | $261,080 | $191,189 | $69,891 | $50,853 | $0 | $1,375,332 | $520,000 | $855,332 |
| 6 | $710,989 | $388,009 | $95,522 | $227,457 | $180,369 | $46,952 | $133,417 | $32,915 | $286,698 | $204,287 | $82,411 | $53,904 | $0 | $1,499,097 | $520,000 | $979,097 |
| 7 | $758,846 | $412,887 | $101,827 | $244,132 | $193,396 | $51,001 | $142,395 | $23,260 | $306,920 | $211,106 | $95,814 | $57,138 | $0 | $1,611,403 | $520,000 | $1,091,403 |
| 8 | $816,827 | $442,113 | $107,814 | $266,900 | $211,006 | $57,202 | $153,805 | $12,328 | $336,338 | $225,840 | $110,499 | $60,566 | $0 | $1,749,770 | $520,000 | $1,229,770 |
| 9 | $878,292 | $473,085 | $114,154 | $291,053 | $229,657 | $63,774 | $165,883 | $0 | $367,405 | $240,866 | $126,539 | $64,200 | $0 | $1,896,543 | $520,000 | $1,376,543 |
| 10 | $943,446 | $505,907 | $120,866 | $316,673 | $249,408 | $70,739 | $178,669 | $0 | $400,211 | $256,198 | $144,013 | $68,052 | $0 | $2,066,055 | $520,000 | $1,546,055 |
| 11 | $1,012,509 | $540,687 | $127,973 | $343,849 | $270,323 | $78,121 | $192,203 | $0 | $434,850 | $271,852 | $162,998 | $72,135 | $0 | $2,246,626 | $520,000 | $1,726,626 |
| 12 | $1,085,711 | $577,541 | $135,498 | $372,673 | $292,469 | $85,942 | $206,527 | $0 | $471,422 | $287,842 | $183,580 | $76,463 | $0 | $2,438,940 | $520,000 | $1,918,940 |
| 13 | $1,163,299 | $616,592 | $143,465 | $403,242 | $315,917 | $94,230 | $221,688 | $0 | $510,033 | $304,185 | $205,848 | $81,051 | $0 | $2,643,724 | $520,000 | $2,123,724 |
| 14 | $1,245,530 | $657,969 | $151,901 | $435,660 | $340,742 | $103,010 | $237,733 | $0 | $551,129 | $321,233 | $229,896 | $85,914 | $0 | $2,862,409 | $520,000 | $2,342,409 |
| 15 | $1,321,276 | $696,482 | $160,832 | $463,962 | $362,267 | $109,933 | $252,335 | $0 | $586,364 | $330,936 | $255,428 | $91,069 | $0 | $3,023,139 | $520,000 | $2,503,139 |
| 16 | $1,403,317 | $739,046 | $170,289 | $493,982 | $385,061 | $117,271 | $267,790 | $0 | $623,670 | $341,085 | $282,585 | $96,533 | $0 | $3,195,563 | $518,084 | $2,677,479 |
| 17 | $1,364,718 | $707,898 | $133,792 | $523,028 | $407,009 | $123,955 | $283,054 | $0 | $628,644 | $317,370 | $311,274 | $102,325 | $0 | $3,228,536 | $493,692 | $2,734,844 |
| 18 | $1,323,849 | $673,426 | $96,641 | $553,782 | $430,209 | $131,021 | $299,188 | $0 | $618,851 | $278,660 | $340,192 | $108,465 | $0 | $3,248,270 | $454,675 | $2,793,595 |
| 19 | $1,280,577 | $635,405 | $58,827 | $586,344 | $454,731 | $138,489 | $316,242 | $0 | $653,681 | $285,022 | $368,659 | $114,973 | $0 | $3,314,236 | $457,008 | $2,857,229 |
| 20 | $1,264,407 | $602,505 | $41,081 | $620,821 | $480,650 | $146,383 | $334,268 | $0 | $690,475 | $291,747 | $398,728 | $121,871 | $0 | $3,413,511 | $459,509 | $2,954,002 |
| 21 | $1,247,285 | $566,086 | $23,874 | $657,325 | $508,048 | $154,727 | $353,321 | $0 | $729,345 | $298,855 | $430,490 | $129,183 | $0 | $3,518,395 | $462,193 | $3,056,202 |
| 22 | $1,258,181 | $536,927 | $25,277 | $695,976 | $537,006 | $163,546 | $373,460 | $0 | $770,407 | $306,367 | $464,040 | $136,934 | $0 | $3,658,227 | $465,070 | $3,193,157 |
| 23 | $1,269,717 | $506,054 | $26,764 | $736,900 | $567,616 | $172,868 | $394,747 | $0 | $813,784 | $314,305 | $499,479 | $145,150 | $0 | $3,806,026 | $468,157 | $3,337,870 |
| 24 | $1,281,932 | $473,365 | $28,337 | $780,229 | $599,970 | $182,722 | $417,248 | $0 | $859,608 | $322,695 | $536,913 | $153,860 | $0 | $3,962,247 | $471,467 | $3,490,780 |
| 25 | $1,294,865 | $438,754 | $30,004 | $826,107 | $634,168 | $193,137 | $441,031 | $0 | $908,017 | $331,562 | $576,455 | $163,091 | $0 | $4,127,369 | $475,017 | $3,652,352 |
| 26 | $1,308,558 | $402,108 | $31,768 | $874,682 | $670,316 | $204,146 | $466,170 | $0 | $959,156 | $340,932 | $618,224 | $172,877 | $0 | $4,301,898 | $478,824 | $3,823,074 |
| 27 | $1,323,056 | $363,307 | $33,636 | $926,113 | $708,524 | $215,782 | $492,742 | $0 | $1,013,179 | $350,834 | $662,345 | $183,249 | $0 | $4,486,373 | $482,908 | $4,003,465 |
| 28 | $1,330,086 | $364,579 | $35,614 | $929,894 | $748,909 | $228,082 | $520,828 | $0 | $1,076,432 | $367,481 | $708,951 | $0 | $183,249 | $4,668,227 | $487,288 | $4,180,939 |
| 29 | $1,335,487 | $365,345 | $37,708 | $932,434 | $791,597 | $241,082 | $550,515 | $0 | $1,144,772 | $386,305 | $758,467 | $0 | $183,988 | $4,860,605 | $491,985 | $4,368,620 |
| 30 | $1,339,101 | $365,564 | $39,925 | $933,612 | $836,718 | $254,824 | $581,894 | $0 | $1,218,529 | $407,403 | $811,126 | $0 | $184,496 | $5,063,072 | $497,022 | $4,566,050 |
| 31 | $1,340,780 | $365,198 | $42,273 | $933,309 | $884,411 | $269,349 | $615,062 | $0 | $1,298,042 | $430,864 | $867,179 | $0 | $184,751 | $5,276,176 | $502,425 | $4,773,751 |
| 32 | $1,340,379 | $364,212 | $44,758 | $931,409 | $934,823 | $284,702 | $650,121 | $0 | $1,383,659 | $456,770 | $926,889 | $0 | $184,732 | $5,500,499 | $508,220 | $4,992,279 |
| 33 | $1,337,764 | $362,573 | $47,390 | $927,801 | $988,108 | $300,930 | $687,178 | $0 | $1,475,733 | $485,196 | $990,537 | $0 | $184,419 | $5,736,663 | $514,434 | $5,222,229 |
| 34 | $1,332,811 | $360,253 | $50,177 | $922,382 | $1,044,430 | $318,083 | $726,347 | $0 | $1,574,624 | $516,203 | $1,058,421 | $0 | $183,795 | $5,985,335 | $521,100 | $5,464,236 |
| 35 | $1,325,408 | $357,227 | $53,127 | $915,055 | $1,103,962 | $336,213 | $767,749 | $0 | $1,680,696 | $549,842 | $1,130,853 | $0 | $182,841 | $6,247,224 | $528,248 | $5,718,976 |
| 36 | $1,315,461 | $353,476 | $56,251 | $905,734 | $1,166,888 | $355,378 | $811,510 | $0 | $1,794,318 | $586,152 | $1,208,165 | $0 | $181,543 | $6,523,089 | $535,915 | $5,987,174 |
| 37 | $1,302,856 | $348,951 | $59,558 | $894,346 | $1,233,401 | $375,634 | $857,766 | $0 | $1,915,889 | $625,185 | $1,290,704 | $0 | $179,889 | $6,813,731 | $544,137 | $6,269,594 |
| 38 | $1,287,536 | $343,647 | $63,060 | $880,828 | $1,303,704 | $397,045 | $906,659 | $0 | $2,045,784 | $666,949 | $1,378,835 | $0 | $177,868 | $7,120,017 | $552,956 | $6,567,061 |
| 39 | $1,269,406 | $337,599 | $66,768 | $865,038 | $1,378,016 | $419,677 | $958,339 | $0 | $2,184,424 | $711,483 | $1,472,941 | $0 | $175,474 | $7,442,857 | $562,414 | $6,880,443 |
| 40 | $1,248,423 | $330,779 | $70,694 | $846,949 | $1,456,563 | $443,598 | $1,012,964 | $0 | $2,332,212 | $758,787 | $1,573,424 | $0 | $172,685 | $7,783,211 | $572,558 | $7,210,653 |
| 41 | $1,224,697 | $323,205 | $74,851 | $826,642 | $1,539,587 | $468,884 | $1,070,703 | $0 | $2,489,456 | $808,750 | $1,680,706 | $0 | $169,501 | $8,142,158 | $583,437 | $7,558,721 |
| 42 | $1,198,149 | $314,866 | $79,252 | $804,030 | $1,627,343 | $495,610 | $1,131,733 | $0 | $2,656,632 | $861,410 | $1,795,221 | $0 | $165,944 | $8,520,811 | $595,105 | $7,925,705 |
| 43 | $1,168,853 | $305,798 | $83,912 | $779,143 | $1,720,102 | $523,860 | $1,196,242 | $0 | $2,834,117 | $916,691 | $1,917,426 | $0 | $162,004 | $8,920,351 | $607,619 | $8,312,732 |
| 44 | $1,136,801 | $296,012 | $88,846 | $751,942 | $1,818,147 | $553,720 | $1,264,428 | $0 | $3,022,382 | $974,586 | $2,047,796 | $0 | $157,695 | $9,342,028 | $621,040 | $8,720,988 |
| 45 | $1,102,167 | $285,593 | $94,071 | $722,503 | $1,921,782 | $585,282 | $1,336,500 | $0 | $3,221,783 | $1,034,958 | $2,186,825 | $0 | $153,015 | $9,787,196 | $635,434 | $9,151,762 |
| 46 | $1,065,012 | $274,569 | $99,602 | $690,842 | $2,031,323 | $618,643 | $1,412,680 | $0 | $3,432,727 | $1,097,700 | $2,335,027 | $0 | $147,988 | $10,257,214 | $650,872 | $9,606,342 |
| 47 | $1,025,629 | $263,009 | $105,459 | $657,161 | $2,147,109 | $653,905 | $1,493,203 | $0 | $3,655,576 | $1,162,643 | $2,492,933 | $0 | $142,623 | $10,753,664 | $667,429 | $10,086,235 |
| 48 | $984,120 | $250,937 | $111,659 | $621,523 | $2,269,494 | $691,178 | $1,578,316 | $0 | $3,890,857 | $1,229,768 | $2,661,089 | $0 | $136,970 | $11,278,194 | $685,186 | $10,593,007 |
| 49 | $940,731 | $238,416 | $118,225 | $584,091 | $2,398,855 | $730,575 | $1,668,280 | $0 | $4,139,041 | $1,298,972 | $2,840,068 | $0 | $131,047 | $11,832,565 | $704,231 | $11,128,334 |
| 50 | $895,597 | $225,517 | $125,177 | $544,903 | $2,535,590 | $772,218 | $1,763,372 | $0 | $4,400,661 | $1,370,197 | $3,030,464 | $0 | $124,893 | $12,418,568 | $724,657 | $11,693,911 |

### Taxes & SM

| Year | Prim MTR | Spouse MTR | Bracket Gap | RRSP Tax Savings | SM Tax Savings | SM Interest | QC Deduct. Int | QC Carry-Fwd | SM Deduct % | SM Readvanced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 45.71% | 36.12% | 9.59% | $16,294 | $247 | $1,046 | $3,217 | $0 | 51.64% | $19,195 |
| 2 | 47.46% | 36.12% | 11.34% | $19,225 | $555 | $2,140 | $3,744 | $0 | 54.66% | $20,077 |
| 3 | 47.46% | 36.12% | 11.34% | $10,718 | $890 | $3,285 | $4,342 | $0 | 57.08% | $21,000 |
| 4 | 47.46% | 36.12% | 11.34% | $5,374 | $1,258 | $4,482 | $5,005 | $0 | 59.12% | $21,964 |
| 5 | 47.46% | 36.12% | 11.34% | $5,402 | $1,654 | $5,734 | $5,723 | $0 | 60.79% | $22,973 |
| 6 | 47.46% | 36.12% | 11.34% | $5,551 | $2,046 | $7,043 | $6,501 | $0 | 62.28% | $24,029 |
| 7 | 47.46% | 36.12% | 11.34% | $2,323 | $2,470 | $8,413 | $7,374 | $0 | 64.04% | $25,133 |
| 8 | 45.71% | 36.12% | 9.59% | $5,006 | $2,944 | $9,846 | $8,291 | $0 | 65.40% | $26,287 |
| 9 | 45.71% | 36.12% | 9.59% | $5,034 | $3,453 | $11,344 | $9,266 | $0 | 66.60% | $27,495 |
| 10 | 45.71% | 36.12% | 9.59% | $5,062 | $3,966 | $12,912 | $10,299 | $0 | 67.65% | $28,758 |
| 11 | 45.71% | 36.12% | 9.59% | $5,091 | $4,379 | $14,551 | $11,392 | $0 | 68.60% | $30,079 |
| 12 | 45.71% | 36.12% | 9.59% | $5,084 | $4,810 | $16,266 | $12,548 | $0 | 69.46% | $31,461 |
| 13 | 45.71% | 36.12% | 9.59% | $4,979 | $5,165 | $18,059 | $13,768 | $0 | 70.25% | $32,906 |
| 14 | 41.12% | 36.12% | 5.00% | $4,960 | $5,530 | $19,935 | $15,056 | $0 | 70.98% | $34,418 |
| 15 | 25.69% | 36.12% | -10.43% | $916 | $0 | $21,897 | $16,493 | $0 | 72.03% | $35,999 |
| 16 | 25.69% | 36.12% | -10.43% | $934 | $0 | $23,026 | $17,225 | $0 | 72.51% | $20,727 |
| 17 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $17,024 | $0 | 72.51% | $0 |
| 18 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,813 | $0 | 72.51% | $0 |
| 19 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $15,479 | $1,216 | 72.51% | $0 |
| 20 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,352 | $1,560 | 72.51% | $0 |
| 21 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $17,275 | $981 | 72.51% | $0 |
| 22 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $17,677 | $0 | 72.51% | $0 |
| 23 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 24 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 25 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 26 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 27 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 28 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 29 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 30 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 31 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 32 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 33 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 34 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 35 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 36 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 37 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 38 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 39 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 40 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 41 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 42 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 43 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 44 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 45 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 46 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 47 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 48 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 49 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |
| 50 | 25.69% | 25.69% | 0.00% | $0 | $0 | $23,026 | $16,696 | $0 | 72.51% | $0 |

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
