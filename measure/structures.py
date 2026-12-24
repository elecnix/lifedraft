"""Run from the root of a checkout of main. main: does a structure option count the balance already drawn? mortgage 100,000, 350,000 drawn of 400,000, limit 520,000"""
import sys,os,json,logging; logging.disable(50); sys.path.insert(0,os.getcwd())
import input_contract
from property_structure import apply_structure_overlay,apply_sourcing_overlay
from scenario_overlay import apply_overlay,ScenarioOverlay
doc=json.load(open('examples/lifedraft/minimal-two-adult/input.json')); kind={x['kind']:x for x in doc['liabilities']}
kind['mortgage']['balance']['amount']=100_000; kind['heloc']['limit']=400_000; kind['heloc']['balance']['amount']=350_000
del doc['decisions']['mortgage']['structure_options']
cfg=input_contract.to_internal_config(doc)
def show(n,p): print(f"  {n}: mortgage {p['mortgage_balance']:,.0f} drawn {p.get('heloc_opening_balance',0):,.0f} room {p.get('margin_available')} total {p['mortgage_balance']+p.get('heloc_opening_balance',0)+(p.get('margin_available') or 0):,.0f} has room key {'margin_available' in p}")
for share,ra in ((0.0,False),(0.0,True),(0.3,False),(0.5,False),(0.8,False),(1.0,False)):
    st=dict(id='s',label=f'share {share}',revolving_share=share,readvanceable=ra,revolving_rate=.0545,revolving_rate_type='variable'); print(share,ra)
    for n,f in (('structure alone',lambda: apply_structure_overlay(cfg['property'],st)),('sourcing after a 70,000 refinance',lambda: apply_sourcing_overlay(apply_overlay(cfg,ScenarioOverlay(label='x',cash_out=70_000,refinance_amortization_years=25))['property'],st))):
        try: show(n,f())
        except Exception as e: print('  ',n,type(e).__name__,str(e)[:200])
