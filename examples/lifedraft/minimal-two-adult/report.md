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
| Fill Registered Room Yes (Readvanceable) Yes (Stagger Years) | $9,420,106 |
| Fill Registered Room No No | $5,892,006 |

## Optimal Refinance Level

| Readvanceable Mortgage | Staggered Deduction | No Refinance | Fill Registered Room | Maximum Refinance (80%) | Best |
| --- | --- | --- | --- | --- | --- |
| Yes (Readvanceable) | Yes (Stagger Years) | $0 | $9,420,106 | $0 | Fill Registered Room |
| No | No | $0 | $5,892,006 | $0 | Fill Registered Room |

## Top 15 Scenarios

| # | Scenario | Loan-to-Value | Net Benefit | Liquid NW | Assets | Debt | Decumulation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | ? | 80.0% | $9,420,106 | $11,524,753 | $12,271,316 | $746,563 |  |
| 2 | ? | 80.0% | $9,338,452 | $11,401,269 | $12,147,832 | $746,563 |  |
| 3 | ? | 80.0% | $9,252,475 | $11,337,389 | $12,083,952 | $746,563 |  |
| 4 | ? | 80.0% | $9,003,872 | $11,670,369 | $12,416,932 | $746,563 |  |
| 5 | ? | 80.0% | $9,003,872 | $11,670,369 | $12,416,932 | $746,563 |  |
| 6 | ? | 80.0% | $8,877,242 | $10,892,467 | $11,655,039 | $762,572 |  |
| 7 | ? | 80.0% | $8,828,698 | $10,801,234 | $11,563,807 | $762,572 |  |
| 8 | ? | 80.0% | $8,820,443 | $11,416,548 | $12,163,111 | $746,563 |  |
| 9 | ? | 80.0% | $8,725,213 | $10,722,122 | $11,484,694 | $762,572 |  |
| 10 | ? | 80.0% | $8,666,876 | $10,708,917 | $11,455,480 | $746,563 |  |
| 11 | ? | 80.0% | $8,629,283 | $10,632,788 | $11,379,351 | $746,563 |  |
| 12 | ? | 80.0% | $8,524,416 | $10,548,975 | $11,295,538 | $746,563 |  |
| 13 | ? | 80.0% | $8,482,335 | $11,047,852 | $11,810,424 | $762,572 |  |
| 14 | ? | 80.0% | $8,482,335 | $11,047,852 | $11,810,424 | $762,572 |  |
| 15 | ? | 80.0% | $8,316,165 | $10,822,288 | $11,584,860 | $762,572 |  |

## Year-by-Year Breakdown — #1 Scenario: ?

### Balances

| Year | Total RRSP | RRSP (Primary) | Spousal RRSP | RRSP (Spouse) | Total TFSA | TFSA (Primary) | TFSA (Spouse) | RESP | Non-Reg | Non-Reg ACB | Unreal. Gains | CRI/LIRA | LIF | Total Assets | Total Debt | Net Worth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | $463,754 | $266,818 | $63,528 | $133,409 | $103,586 | $19,026 | $84,560 | $27,264 | $166,083 | $135,832 | $30,251 | $40,280 | $0 | $907,041 | $529,642 | $377,399 |
| 2 | $514,507 | $290,795 | $70,026 | $153,686 | $120,523 | $25,627 | $94,896 | $30,833 | $192,810 | $154,139 | $38,671 | $42,697 | $0 | $1,009,345 | $526,588 | $482,757 |
| 3 | $561,627 | $313,847 | $76,128 | $171,652 | $135,316 | $31,049 | $104,267 | $34,273 | $215,929 | $167,829 | $48,101 | $45,259 | $0 | $1,120,316 | $523,322 | $596,993 |
| 4 | $608,374 | $337,145 | $82,219 | $189,011 | $149,477 | $36,043 | $113,434 | $37,730 | $237,891 | $179,402 | $58,489 | $47,974 | $0 | $1,238,322 | $520,000 | $718,322 |
| 5 | $657,943 | $361,838 | $88,677 | $207,428 | $164,478 | $41,338 | $123,140 | $41,402 | $261,080 | $191,189 | $69,891 | $50,853 | $0 | $1,364,175 | $520,000 | $844,175 |
| 6 | $710,989 | $388,009 | $95,522 | $227,457 | $180,369 | $46,952 | $133,417 | $32,915 | $286,698 | $204,287 | $82,411 | $53,904 | $0 | $1,487,605 | $520,000 | $967,605 |
| 7 | $758,846 | $412,887 | $101,827 | $244,132 | $193,396 | $51,001 | $142,395 | $23,260 | $306,920 | $211,106 | $95,814 | $57,138 | $0 | $1,599,567 | $520,000 | $1,079,567 |
| 8 | $816,827 | $442,113 | $107,814 | $266,900 | $211,006 | $57,202 | $153,805 | $12,328 | $336,338 | $225,840 | $110,499 | $60,566 | $0 | $1,737,578 | $520,000 | $1,217,578 |
| 9 | $878,292 | $473,085 | $114,154 | $291,053 | $229,657 | $63,774 | $165,883 | $0 | $367,405 | $240,866 | $126,539 | $64,200 | $0 | $1,883,986 | $520,000 | $1,363,986 |
| 10 | $943,446 | $505,907 | $120,866 | $316,673 | $249,408 | $70,739 | $178,669 | $0 | $400,211 | $256,198 | $144,013 | $68,052 | $0 | $2,053,122 | $520,000 | $1,533,122 |
| 11 | $1,012,509 | $540,687 | $127,973 | $343,849 | $270,323 | $78,121 | $192,203 | $0 | $434,850 | $271,852 | $162,998 | $72,135 | $0 | $2,233,304 | $520,000 | $1,713,304 |
| 12 | $1,085,711 | $577,541 | $135,498 | $372,673 | $292,469 | $85,942 | $206,527 | $0 | $471,422 | $287,842 | $183,580 | $76,463 | $0 | $2,425,219 | $520,000 | $1,905,219 |
| 13 | $1,163,299 | $616,592 | $143,465 | $403,242 | $315,917 | $94,230 | $221,688 | $0 | $510,033 | $304,185 | $205,848 | $81,051 | $0 | $2,629,591 | $520,000 | $2,109,591 |
| 14 | $1,245,530 | $657,969 | $151,901 | $435,660 | $340,742 | $103,010 | $237,733 | $0 | $551,129 | $321,233 | $229,896 | $85,914 | $0 | $2,847,852 | $520,000 | $2,327,852 |
| 15 | $1,321,276 | $696,482 | $160,832 | $463,962 | $362,267 | $109,933 | $252,335 | $0 | $586,364 | $330,936 | $255,428 | $91,069 | $0 | $3,004,827 | $520,000 | $2,484,827 |
| 16 | $1,403,317 | $739,046 | $170,289 | $493,982 | $385,061 | $117,271 | $267,790 | $0 | $615,968 | $333,382 | $282,585 | $96,533 | $0 | $3,187,861 | $533,074 | $2,654,787 |
| 17 | $1,364,718 | $707,898 | $133,792 | $523,028 | $407,009 | $123,955 | $283,054 | $0 | $605,611 | $294,691 | $310,920 | $102,325 | $0 | $3,205,503 | $495,867 | $2,709,637 |
| 18 | $1,323,849 | $673,426 | $96,641 | $553,782 | $430,209 | $131,021 | $299,188 | $0 | $594,349 | $255,571 | $338,778 | $108,465 | $0 | $3,223,768 | $457,008 | $2,766,760 |
| 19 | $1,280,577 | $635,405 | $58,827 | $586,344 | $454,731 | $138,489 | $316,242 | $0 | $627,734 | $261,616 | $366,118 | $114,973 | $0 | $3,288,289 | $459,509 | $2,828,779 |
| 20 | $1,264,407 | $602,505 | $41,081 | $620,821 | $480,650 | $146,383 | $334,268 | $0 | $663,001 | $268,007 | $394,994 | $121,871 | $0 | $3,386,037 | $462,193 | $2,923,844 |
| 21 | $1,247,285 | $566,086 | $23,874 | $657,325 | $508,048 | $154,727 | $353,321 | $0 | $700,257 | $274,765 | $425,492 | $129,183 | $0 | $3,489,307 | $465,070 | $3,024,236 |
| 22 | $1,258,181 | $536,927 | $25,277 | $695,976 | $537,006 | $163,546 | $373,460 | $0 | $739,614 | $281,911 | $457,704 | $136,934 | $0 | $3,627,435 | $468,157 | $3,159,278 |
| 23 | $1,269,717 | $506,054 | $26,764 | $736,900 | $567,616 | $172,868 | $394,747 | $0 | $781,192 | $289,466 | $491,726 | $145,150 | $0 | $3,773,434 | $471,467 | $3,301,967 |
| 24 | $1,281,932 | $473,365 | $28,337 | $780,229 | $599,970 | $182,722 | $417,248 | $0 | $825,113 | $297,453 | $527,661 | $153,860 | $0 | $3,927,752 | $475,017 | $3,452,735 |
| 25 | $1,294,865 | $438,754 | $30,004 | $826,107 | $634,168 | $193,137 | $441,031 | $0 | $871,512 | $305,897 | $565,616 | $163,091 | $0 | $4,090,864 | $478,824 | $3,612,040 |
| 26 | $1,308,558 | $402,108 | $31,768 | $874,682 | $670,316 | $204,146 | $466,170 | $0 | $920,528 | $314,823 | $605,706 | $172,877 | $0 | $4,263,271 | $482,908 | $3,780,363 |
| 27 | $1,323,056 | $363,307 | $33,636 | $926,113 | $708,524 | $215,782 | $492,742 | $0 | $972,309 | $324,259 | $648,050 | $183,249 | $0 | $4,445,503 | $487,288 | $3,958,216 |
| 28 | $1,330,086 | $364,579 | $35,614 | $929,894 | $748,909 | $228,082 | $520,828 | $0 | $1,033,193 | $340,417 | $692,776 | $0 | $183,249 | $4,624,987 | $491,985 | $4,133,003 |
| 29 | $1,335,487 | $365,345 | $37,708 | $932,434 | $791,597 | $241,082 | $550,515 | $0 | $1,099,030 | $358,727 | $740,303 | $0 | $183,988 | $4,814,863 | $497,022 | $4,317,840 |
| 30 | $1,339,101 | $365,564 | $39,925 | $933,612 | $836,718 | $254,824 | $581,894 | $0 | $1,170,142 | $379,284 | $790,858 | $0 | $184,496 | $5,014,686 | $502,425 | $4,512,261 |
| 31 | $1,340,780 | $365,198 | $42,273 | $933,309 | $884,411 | $269,349 | $615,062 | $0 | $1,246,863 | $402,178 | $844,685 | $0 | $184,751 | $5,224,996 | $508,220 | $4,716,776 |
| 32 | $1,340,379 | $364,212 | $44,758 | $931,409 | $934,823 | $284,702 | $650,121 | $0 | $1,329,529 | $427,488 | $902,041 | $0 | $184,732 | $5,446,368 | $514,434 | $4,931,934 |
| 33 | $1,337,764 | $362,573 | $47,390 | $927,801 | $988,108 | $300,930 | $687,178 | $0 | $1,418,485 | $455,286 | $963,199 | $0 | $184,419 | $5,679,416 | $521,100 | $5,158,316 |
| 34 | $1,332,811 | $360,253 | $50,177 | $922,382 | $1,044,430 | $318,083 | $726,347 | $0 | $1,514,083 | $485,634 | $1,028,449 | $0 | $183,795 | $5,924,794 | $528,248 | $5,396,546 |
| 35 | $1,325,408 | $357,227 | $53,127 | $915,055 | $1,103,962 | $336,213 | $767,749 | $0 | $1,616,676 | $518,579 | $1,098,097 | $0 | $182,841 | $6,183,204 | $535,915 | $5,647,289 |
| 36 | $1,315,461 | $353,476 | $56,251 | $905,734 | $1,166,888 | $355,378 | $811,510 | $0 | $1,726,623 | $554,159 | $1,172,464 | $0 | $181,543 | $6,455,394 | $544,137 | $5,911,257 |
| 37 | $1,302,856 | $348,951 | $59,558 | $894,346 | $1,233,401 | $375,634 | $857,766 | $0 | $1,844,312 | $592,423 | $1,251,889 | $0 | $179,889 | $6,742,154 | $552,956 | $6,189,198 |
| 38 | $1,287,536 | $343,647 | $63,060 | $880,828 | $1,303,704 | $397,045 | $906,659 | $0 | $1,970,106 | $633,379 | $1,336,727 | $0 | $177,868 | $7,044,339 | $562,414 | $6,481,925 |
| 39 | $1,269,406 | $337,599 | $66,768 | $865,038 | $1,378,016 | $419,677 | $958,339 | $0 | $2,104,413 | $677,061 | $1,427,352 | $0 | $175,474 | $7,362,846 | $572,558 | $6,790,288 |
| 40 | $1,248,423 | $330,779 | $70,694 | $846,949 | $1,456,563 | $443,598 | $1,012,964 | $0 | $2,247,624 | $723,469 | $1,524,155 | $0 | $172,685 | $7,698,623 | $583,437 | $7,115,186 |
| 41 | $1,224,697 | $323,205 | $74,851 | $826,642 | $1,539,587 | $468,884 | $1,070,703 | $0 | $2,400,034 | $772,488 | $1,627,546 | $0 | $169,501 | $8,052,735 | $595,105 | $7,457,630 |
| 42 | $1,198,149 | $314,866 | $79,252 | $804,030 | $1,627,343 | $495,610 | $1,131,733 | $0 | $2,562,101 | $824,154 | $1,737,947 | $0 | $165,944 | $8,426,280 | $607,619 | $7,818,661 |
| 43 | $1,168,853 | $305,798 | $83,912 | $779,143 | $1,720,102 | $523,860 | $1,196,242 | $0 | $2,734,190 | $878,386 | $1,855,804 | $0 | $162,004 | $8,820,424 | $621,040 | $8,199,384 |
| 44 | $1,136,801 | $296,012 | $88,846 | $751,942 | $1,818,147 | $553,720 | $1,264,428 | $0 | $2,916,755 | $935,178 | $1,981,577 | $0 | $157,695 | $9,236,401 | $635,434 | $8,600,967 |
| 45 | $1,102,167 | $285,593 | $94,071 | $722,503 | $1,921,782 | $585,282 | $1,336,500 | $0 | $3,110,135 | $994,387 | $2,115,747 | $0 | $153,015 | $9,675,548 | $650,872 | $9,024,676 |
| 46 | $1,065,012 | $274,569 | $99,602 | $690,842 | $2,031,323 | $618,643 | $1,412,680 | $0 | $3,314,717 | $1,055,903 | $2,258,814 | $0 | $147,988 | $10,139,204 | $667,429 | $9,471,775 |
| 47 | $1,025,629 | $263,009 | $105,459 | $657,161 | $2,147,109 | $653,905 | $1,493,203 | $0 | $3,530,845 | $1,119,555 | $2,411,290 | $0 | $142,623 | $10,628,934 | $685,186 | $9,943,747 |
| 48 | $984,120 | $250,937 | $111,659 | $621,523 | $2,269,494 | $691,178 | $1,578,316 | $0 | $3,759,027 | $1,185,318 | $2,573,709 | $0 | $136,970 | $11,146,364 | $704,231 | $10,442,133 |
| 49 | $940,731 | $238,416 | $118,225 | $584,091 | $2,398,855 | $730,575 | $1,668,280 | $0 | $3,999,711 | $1,253,087 | $2,746,625 | $0 | $131,047 | $11,693,236 | $724,657 | $10,968,579 |
| 50 | $895,597 | $225,517 | $125,177 | $544,903 | $2,535,590 | $772,218 | $1,763,372 | $0 | $4,253,409 | $1,322,798 | $2,930,611 | $0 | $124,893 | $12,271,316 | $746,563 | $11,524,753 |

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
