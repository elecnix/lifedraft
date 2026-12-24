import sys, pathlib, shutil, os
base=pathlib.Path(sys.argv[1]); work=pathlib.Path(sys.argv[2])
M={
"m01_owns_home_ge0":("config_access.py","    return prop['house_value'] > 0\n","    return prop['house_value'] >= 0\n"),
"m02_mortgage_owed_zero":("config_access.py","    return prop['mortgage_balance']\n","    return 0.0\n"),
"m03_no_zero_home_refusal":("contract_principal.py",'principal["value"]["amount"] == 0:','principal["value"]["amount"] == -1:'),
"m05_no_do_nothing":("simulate.py",'    if not anchors["refinance"]:\n','    if False:\n'),
"m06_always_do_nothing_first":("simulate.py",'    if not anchors["refinance"]:\n        anchors["refinance"] = [{"id": "no_refinance", "label": "No refinance", "cash_out": 0}]\n','    anchors["refinance"] = [{"id": "no_refinance", "label": "No refinance", "cash_out": 0}] + anchors["refinance"]\n'),
"m07_ltv_zero_not_none":("simulate.py",'    if not owns_home(base_cfg):\n        return None\n    return (mort','    if not owns_home(base_cfg):\n        return 0.0\n    return (mort'),
"m08_rate_always_reported":("simulate.py",'if prices_a_loan else None','if True else None'),
"m09_landlord_rate_lost":("simulate.py",'prices_a_loan = owns_home(base_cfg) or mortgage_owed(base_cfg) > 0','prices_a_loan = owns_home(base_cfg)'),
"m10_cell_dash_if_missing":("output_plugins.py",'''return f"{row.num('ltv'):.1%}" if owns_home(cfg) else "—"''','''return f"{row.num('ltv'):.1%}" if row.has('ltv') else "—"'''),
"m11_sources_uses_kept":("output_plugins.py",'            sources_uses = ""  # both','            pass  # both'),
"m12_catbest_zero":("output_plugins.py","'ltv': b.num('ltv') if has_home else None,","'ltv': b.num('ltv') if has_home else 0.0,"),
"m13_json_situation_zero":("output_plugins.py","        'house_value': home.get('house_value'),","        'house_value': home.get('house_value', 0),"),
"m14_markdown_has_home":("output_plugins.py","        has_home = owns_home(self.base_cfg)\n        parts","        has_home = True\n        parts"),
"m15_discovery_leaks_refi":("simulate.py",'print_discovery({**anchors, "refinance": [], "mortgage_structure": [],','print_discovery({**anchors,'),
"m16_enumerate_uses_anchors":("simulate.py",'    mortgages, refinances = _loan_plans(base_cfg, anchors)\n    \n    members','    mortgages, refinances = anchors["mortgage"], anchors["refinance"]\n    \n    members'),
"m17_landlord_renewals_dropped":("simulate.py",'    if mortgage_owed(base_cfg) == 0:\n        # The rate','    if True:\n        # The rate'),
"m18_heloc_rate_default":("simulate.py",'else resolve_heloc_rate(base_cfg))','else 0.05)'),
"m19_optimize_silent":("simulate.py",'if args.optimize and not has_home:','if False:'),
"m20_cat_console_refi_level":("simulate.py",'    if has_home:\n        print_optimal','    if True:\n        print_optimal'),
"m21_absent_house_value_owned":("config_access.py","    if prop is None or 'house_value' not in prop:\n        return False\n","    if prop is None or 'house_value' not in prop:\n        return True\n"),
"m22_text_report_house0":("output_plugins.py","        if owns_home(self.base_cfg):\n            lines.append","        if True:\n            lines.append"),
"m23_scipy_drops_ltv_line":("simulate.py","                    row['ltv'] = _loan_to_value(base_cfg, row['cash_out'])\n",""),
"m24_home_ltv_ignores_mortgage":("simulate.py",'return (mortgage_owed(base_cfg) + cash_out) / base','return cash_out / base'),
"n01_spouse_required":("simulate.py",'if m["role"] == "spouse"), None)','if m["role"] == "spouse"))'),
"n02_structure_tested_without_home":("contract_decisions.py",'if owns_home({"property": prop_cfg}):','if True:'),
"n03_csv_zero_blank":("simulate.py",'"" if r.get("ltv") is None else','"" if not r.get("ltv") else'),
"n04_unsecured_mortgage_accepted":("contract_liabilities.py",'    if principal is None:\n        _refuse','    if False:\n        _refuse'),
"n05_smith_not_named":("simulate.py",'if s["prioritize_readvanceable"]]\n','if False]\n'),
"n06_loan_notice_without_loan":("simulate.py",'if borrows and not declares_rate:','if not declares_rate:'),
"n07_json_refi_levels":("output_plugins.py",'if owns_home(self.base_cfg) else []),','if True else []),'),
"p01_any_debtor":("contract_liabilities.py",'share > 0 and person in couple for','share > 0 for'),
"p02_line_not_checked":("contract_liabilities.py",'not in ("mortgage", "heloc") or','not in ("mortgage",) or'),
"p03_paid_off_refused":("contract_liabilities.py",'debt["balance"]["amount"] == 0):','debt["balance"]["amount"] == -1):'),
"p04_line_smith_not_offered":("simulate.py",'smith = [] if has_readvanceable_facility(cfg) else [','smith = [] if False else ['),
"p05_ltv_of_no_home":("simulate.py",'needed = "" if min_ltv is None else','needed = "" if False else'),
"p06_notice_always":("simulate.py",'borrows = args.optimize or any(plan["cash_out"] > 0 for plan in anchors["refinance"])','borrows = True'),
"p07_notice_only_optimize":("simulate.py",'borrows = args.optimize or any(plan["cash_out"] > 0 for plan in anchors["refinance"])','borrows = args.optimize'),
"n08_grown_child_as_spouse":("simulate.py",'spouse = next((m for m in members if m["role"] == "spouse"), None)','spouse = members[1] if len(members) > 1 else None'),
}
for n,(f,a,b) in M.items():
    d=work/n
    if d.exists(): shutil.rmtree(d)
    shutil.copytree(base,d)
    p=d/f; t=p.read_text(); assert t.count(a)==1,(n,t.count(a)); p.write_text(t.replace(a,b))
print(len(M),"mutants")
