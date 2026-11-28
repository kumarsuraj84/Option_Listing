from pathlib import Path
import sys, json, ast, tempfile
import pandas as pd

repo=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(repo))
from pipeline.allocation import allocate

spec=json.loads((repo/'pipeline_config.json').read_text())['allocation']
elig={'fixed_reqs':['MC_REQ'],'default_req':'BAR_REQ','priority_rules':[]}
levels={'MC_REQ':['STORE_NAME','DEPARTMENT','DISPLAY_TYPE'], 'BAR_REQ':['STORE_NAME','BARCODE']}

def row(b='001', **changes):
    r=dict(BARCODE=b,STORE_NAME='S1',DEPARTMENT='TSHIRT',DISPLAY_TYPE='TABLE',
           DESC4=12,MIN_VALUE=1,MAX_VALUE=2,GRC_Q=100,MC_REQ=100,BAR_REQ=100,
           FILL_RATE=.5,OPTION_LIST_TAG='YES',OPTION_QTY=12)
    r.update(changes);return r

results=[]
def probe(name,rows,cols=None):
    out,bs,stats=allocate(pd.DataFrame(rows),spec,elig,levels)
    chosen=cols or ['BARCODE','STORE_NAME','ALLOC_QTY','MC_REQ_LEFT','BAR_REQ_LEFT','GRC_LEFT']
    result={'name':name,'rows':out[chosen].to_dict('records'),'conflicts':stats['req_key_conflicts']}
    results.append(result);print(json.dumps(result))

probe('nearest_pack_exceeds_requirement',[row(MC_REQ=18,BAR_REQ=18)])
probe('first_option_two_colors_blocks_second_option',[
    row('001',OPTION='A',COLOR='BLACK',MC_REQ=24),
    row('002',OPTION='A',COLOR='WHITE',MC_REQ=24),
    row('003',OPTION='B',COLOR='BLACK',MC_REQ=24)],
    ['BARCODE','OPTION','COLOR','ALLOC_QTY','MC_REQ_LEFT'])
probe('conflicting_shared_requirement_becomes_private',[
    row('001',MC_REQ=12),row('002',MC_REQ=24)])
probe('full_grc_pool_without_80_percent',[row(DESC4=1,MAX_VALUE=2000,GRC_Q=2000,MC_REQ=2000,BAR_REQ=2000)])
probe('listing_quantity_not_enforced',[row(MAX_VALUE=5,MC_REQ=120,BAR_REQ=120,GRC_Q=120,OPTION_QTY=12)])
probe('duplicate_store_barcode_rows_double_grid_allowance',[
    row(MAX_VALUE=1),row(MAX_VALUE=1)])
probe('minimum_larger_than_maximum_silently_reduced',[row(MIN_VALUE=2,MAX_VALUE=1)])
probe('blank_listing_tag_is_eligible',[row(OPTION_LIST_TAG='')])

cfg=json.loads((repo/'pipeline_config.json').read_text())
req_levels={s['out_col']:[m['grid_col'] for m in s.get('match',[])] for s in cfg['requirements'].values()}
out,bs,stats=allocate(pd.DataFrame([row(DISPLAY_TYPE='NON_TABLE',ARTICLE_NAME='AR',
    MRP=499,LIFE_CYCLE='NORMAL',MAX_VALUE=1,ARTICLE_REQ=100,MRP_REQ=0)]),
    spec,cfg['eligible_qty'],req_levels)
result={'name':'zero_mrp_requirement_not_always_a_constraint',
        'rows':out[['MRP','MRP_REQ','ALLOC_QTY']].to_dict('records'),'used_requirements':stats['req_cols']}
results.append(result);print(json.dumps(result))

# Test only the pure join helper, without importing modules.py or invoking Oracle.
tree=ast.parse((repo/'pipeline/modules.py').read_text())
fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='_attach_option_flags')
namespace={'pd':pd,'Path':Path,'_OL_KEY_GRID':['STORE_NAME','CONCEPT_NEW','SZ_GRP'],
           '_OL_KEY_FINAL':['store','concept_new','SZ_GRP'],
           '_OL_NEW_COLS':['OPTION_LIST_TAG','OPTION_QTY','OPTION_REMARK']}
exec(compile(ast.Module(body=[fn],type_ignores=[]),str(repo/'pipeline/modules.py'),'exec'),namespace)
with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'final.csv'
    pd.DataFrame([
      dict(store='S1',concept_new='OPTION_A',SZ_GRP='SR',COLOR='BLACK',LIST_Tag='YES',Final_allocate_qty=12,Alloc_Remark='chosen'),
      dict(store='S1',concept_new='OPTION_A',SZ_GRP='SR',COLOR='WHITE',LIST_Tag='NO',Final_allocate_qty=0,Alloc_Remark='not chosen')
    ]).to_csv(f,index=False)
    grid=pd.DataFrame([dict(STORE_NAME='S1',CONCEPT_NEW='OPTION_A',SZ_GRP='SR',COLOR=c) for c in ['BLACK','WHITE']])
    out,stats=namespace['_attach_option_flags'](grid,f)
    result={'name':'color_independent_option_key_collapses_yes_no','rows':out.to_dict('records'),'stats':stats}
    results.append(result);print(json.dumps(result))

# Pure intake functions only, using the flags shipped in the uploaded repository.
tree=ast.parse((repo/'option_listing/grc_filter.py').read_text())
functions=[x for x in tree.body if isinstance(x,ast.FunctionDef)]
ns={'pd':pd,'EXCLUDE_READY_GRC':True,'ALLOW_NEGATIVE_GRC':False}
exec(compile(ast.Module(body=functions,type_ignores=[]),'grc_filter.py','exec'),ns)
data=pd.DataFrame([{'grc_qty':100,'desc6_filter':'PLANNED','concept_new':'A'},
                   {'grc_qty':-20,'desc6_filter':'PLANNED','concept_new':'A'}])
clean,stats=ns['clean_grc'](data,quiet=True)
result={'name':'negative_receipt_reversal_dropped','signed_input_units':int(data.grc_qty.sum()),
        'kept_units':int(clean.grc_qty.sum()),'stats':stats}
results.append(result);print(json.dumps(result))

destination=repo/'output'/'review'/'baseline_probe_results.json'
destination.parent.mkdir(parents=True,exist_ok=True)
destination.write_text(json.dumps(results,indent=2))
print('Observations written to',destination)
