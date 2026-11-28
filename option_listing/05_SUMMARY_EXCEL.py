"""
05_SUMMARY_EXCEL.py
-------------------
Reads ColourDist_Final_YYYYMMDD.csv from OUTPUT folder.
Produces AW26_Allocation_Summary_YYYYMMDD.xlsx with 6 sheets:
  1. Dashboard        - KPIs + grade + display type + cap rules
  2. By_Department    - dept x grade pivot
  3. By_Store         - store req vs allocated vs fulfil %
  4. By_Article_Colour- article x colour totals
  5. Process_Example  - real step-by-step for top A+ store
  6. Full_Detail      - all rows, frozen header, auto-filter
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from pipeline_config import OUTPUT_DIR, BASE_DIR, CONCEPT_CAP

# ── Colours ───────────────────────────────────────────────────────────────────
C = dict(
    navy="1F4E79", blue="2E75B5", ltblue="D6E4F0", ltblue2="EBF3FB",
    green="375623", ltgreen="E2EFDA", amber="C55A11", ltamber="FCE4D6",
    grey="595959", ltgrey="F2F2F2", white="FFFFFF",
)
GRADE_DARK  = {"A+":"1F4E79","A":"2E75B5","B+":"375623","B":"70AD47","C":"C55A11","D":"595959"}
GRADE_LIGHT = {"A+":"D6E4F0","A":"EBF3FB","B+":"E2EFDA","B":"EAFAEA","C":"FCE4D6","D":"F2F2F2"}
FONT = "Arial"

# ── Style helpers ─────────────────────────────────────────────────────────────
def fl(hex_): return PatternFill("solid", start_color=hex_, fgColor=hex_)
def fn(bold=False, sz=10, color="000000"): return Font(name=FONT, bold=bold, size=sz, color=color)
def al(h="right", wrap=False): return Alignment(horizontal=h, vertical="center", wrap_text=wrap)
def border():
    s = Side(style="thin", color="BFBFBF")
    return Border(left=s, right=s, top=s, bottom=s)

def hdr(ws, r, c, text, bg=C["navy"], fg=C["white"], sz=10, wrap=False):
    cell = ws.cell(r, c, text)
    cell.font = fn(True, sz, fg); cell.fill = fl(bg)
    cell.alignment = al("center", wrap); cell.border = border()
    return cell

def dat(ws, r, c, val, fmt=None, align="right", bg=C["white"], fg="000000", bold=False):
    cell = ws.cell(r, c, val)
    cell.font = fn(bold, color=fg); cell.fill = fl(bg)
    cell.alignment = al(align); cell.border = border()
    if fmt: cell.number_format = fmt
    return cell

def title_row(ws, r, c1, c2, text, bg=C["navy"], sz=13):
    ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
    cell = ws.cell(r, c1, text)
    cell.font = fn(True, sz, C["white"]); cell.fill = fl(bg)
    cell.alignment = al("center"); ws.row_dimensions[r].height = 24

def sub_row(ws, r, c1, c2, text):
    ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
    cell = ws.cell(r, c1, text)
    cell.font = fn(False, 10, C["white"]); cell.fill = fl(C["blue"])
    cell.alignment = al("center"); ws.row_dimensions[r].height = 16

def section(ws, r, c1, c2, text, bg=C["navy"]):
    ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
    cell = ws.cell(r, c1, text)
    cell.font = fn(True, 10, C["white"]); cell.fill = fl(bg)
    cell.alignment = al("left"); ws.row_dimensions[r].height = 20

def col_w(ws, c, w): ws.column_dimensions[get_column_letter(c)].width = w

def tot_row(ws, r, cols, values, bg=C["ltblue"]):
    for c, (val, fmt, bold) in zip(cols, values):
        cell = ws.cell(r, c, val)
        cell.font = fn(bold, color=C["navy"]); cell.fill = fl(bg)
        cell.alignment = al("right"); cell.border = border()
        if fmt: cell.number_format = fmt

# ── Load data ─────────────────────────────────────────────────────────────────
start = datetime.now()
dt    = start.strftime("%Y%m%d")
RUN_DATE = start.strftime("%d %b %Y  %H:%M")

# Find latest ColourDist_Final
finals = sorted(OUTPUT_DIR.glob("ColourDist_Final_????????.csv"))
if not finals:
    raise FileNotFoundError(f"No ColourDist_Final_*.csv in {OUTPUT_DIR}")
csv_path = finals[-1]
print(f"[{start:%Y-%m-%d %H:%M:%S}]  Building Excel summary")
print(f"  Source : {csv_path.name}")

df = pd.read_csv(csv_path)
df.columns = df.columns.str.strip()
df["concept_short"] = df["concept_new"].str.split("|").str[0].str.strip()

TOTAL_UNITS  = int(df["Final_allocate_qty"].sum())
TOTAL_STORES = int(df["store"].nunique())
TOTAL_ART    = int(df["ARTICLE_NAME"].nunique())
TOTAL_CONC   = int(df["concept_new"].nunique())
GRC_RANGE    = csv_path.stem.replace("ColourDist_Final_", "")

wb = Workbook()

# ══════════════════════════════════════════════════════════════════════════════
# S1 — DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════
ws = wb.active; ws.title = "Dashboard"
ws.sheet_view.showGridLines = False

title_row(ws, 1, 1, 11, "AW26 Pre-Winter Allocation  —  Summary Dashboard", sz=16)
sub_row(ws, 2, 1, 11,
    f"Run: {RUN_DATE}   |   File: {csv_path.name}   |   Season: AW26 PREWINTER  |  MENS / LADIES / KIDS")

# KPI cards
kpis = [("Total Units", TOTAL_UNITS, C["navy"], C["ltblue"]),
        ("Stores",       TOTAL_STORES, C["blue"], C["ltblue2"]),
        ("Articles",     TOTAL_ART,   C["green"], C["ltgreen"]),
        ("Concepts",     TOTAL_CONC,  C["amber"], C["ltamber"])]
ws.row_dimensions[4].height = 40; ws.row_dimensions[5].height = 28
col = 1
for title, val, dark, light in kpis:
    ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col+1)
    ws.merge_cells(start_row=5, start_column=col, end_row=5, end_column=col+1)
    tc = ws.cell(4, col, title); tc.font=fn(True,10,C["white"]); tc.fill=fl(dark); tc.alignment=al("center",True)
    vc = ws.cell(5, col, val);   vc.font=fn(True,20,dark);  vc.fill=fl(light); vc.alignment=al("center")
    vc.number_format = "#,##0"
    col += 3

# Grade breakdown
grade_sum = (df.groupby("store_grade")
    .agg(stores=("store","nunique"), total_req=("store_MRP_req","sum"),
         allocated=("Final_allocate_qty","sum"))
    .reindex(["A+","A","B+","B","C","D"]).dropna(how="all").reset_index())
grade_sum["fulfil"] = grade_sum["allocated"] / grade_sum["total_req"].replace(0,1)

R = 8
section(ws, R, 1, 5, "Allocation by Store Grade")
R += 1
for ci, h in enumerate(["Grade","Stores","Total REQ","Allocated","Fulfil %"], 1):
    hdr(ws, R, ci, h, bg=C["blue"])
R += 1
for _, r in grade_sum.iterrows():
    g = str(r["store_grade"])
    bg = GRADE_LIGHT.get(g, C["white"]); dk = GRADE_DARK.get(g, "000000")
    dat(ws,R,1,g,"@","center",bg,dk, bold=True)
    dat(ws,R,2,int(r["stores"]),   fmt="#,##0",bg=bg)
    dat(ws,R,3,int(r["total_req"]),fmt="#,##0",bg=bg)
    dat(ws,R,4,int(r["allocated"]),fmt="#,##0",bg=bg)
    dat(ws,R,5,round(r["fulfil"],4),fmt="0.0%",bg=bg); R+=1
# total
dat(ws,R,1,"TOTAL","@","center",C["navy"],C["white"], bold=True)
ws.cell(R,1).fill=fl(C["navy"]); ws.cell(R,1).font=fn(True,color=C["white"])
dat(ws,R,2,int(grade_sum["stores"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws,R,3,int(grade_sum["total_req"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws,R,4,int(grade_sum["allocated"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws,R,5,f"=D{R}/C{R}","0.0%",bg=C["ltblue"],fg=C["navy"], bold=True); R+=2

# Display type
dt_sum = df.groupby("DISPLAY_TYPE")["Final_allocate_qty"].sum().reset_index()
section(ws, R, 1, 3, "TABLE vs NON-TABLE")
R+=1
for ci,h in enumerate(["Display Type","Units","Share"],1): hdr(ws,R,ci,h,bg=C["blue"])
R+=1
dt_bg = {("TABLE"):C["ltblue"],("NON_TABLE"):C["ltgreen"]}
for _, r in dt_sum.iterrows():
    bg=dt_bg.get(str(r["DISPLAY_TYPE"]),C["white"])
    dat(ws,R,1,r["DISPLAY_TYPE"],"@","center",bg, bold=True)
    dat(ws,R,2,int(r["Final_allocate_qty"]),fmt="#,##0",bg=bg)
    dat(ws,R,3,round(r["Final_allocate_qty"]/TOTAL_UNITS,4) if TOTAL_UNITS else 0,fmt="0.0%",bg=bg); R+=1

# Cap rules
R+=1
section(ws,R,1,5,"Allocation Cap Rules — AW26 PREWINTER")
R+=1
rules=[("Step","Rule","Group By","Cap","Trim"),
       ("8","Grade Cap (alloc_n)","Store x Colour x Concept","COLOUR_DISTRIBUTION_GRID.xlsx","Before Hamilton"),
       ("10b","Concept Cap","Store x Concept x Display Type","A+:120 A:96 B+:96 B:72 C:60 D:60","Highest rank first"),
       ("10c","Demand Cap (NEW)","Store x Article x MRP x Display Type","store_MRP_req","Highest rank first")]
for i,row in enumerate(rules):
    is_h = i==0
    bg = C["blue"] if is_h else (C["ltgrey"] if i%2==0 else C["white"])
    for ci,v in enumerate(row,1):
        c=ws.cell(R,ci,v); c.border=border()
        c.font=fn(is_h,color=C["white"] if is_h else "000000")
        c.fill=fl(bg); c.alignment=al("center",True) if is_h else al("left",True)
    ws.row_dimensions[R].height=22; R+=1

for ci,w in [(1,10),(2,10),(3,12),(4,12),(5,10)]: col_w(ws,ci,w)

# ══════════════════════════════════════════════════════════════════════════════
# S2 — BY DEPARTMENT
# ══════════════════════════════════════════════════════════════════════════════
ws2 = wb.create_sheet("By_Department"); ws2.sheet_view.showGridLines=False

dept = (df.groupby(["DEPARTMENT","store_grade"])["Final_allocate_qty"]
    .sum().unstack(fill_value=0)
    .reindex(columns=["A+","A","B+","B","C","D"],fill_value=0).reset_index())
dept["TOTAL"] = dept[["A+","A","B+","B","C","D"]].sum(axis=1)
dept = dept.sort_values("TOTAL",ascending=False).reset_index(drop=True)

title_row(ws2,1,1,8,"Allocation by Department  x  Store Grade")
grades = ["A+","A","B+","B","C","D","TOTAL"]
for ci,h in enumerate(["Department"]+grades,1):
    bg = GRADE_DARK.get(h,C["navy"])
    hdr(ws2,2,ci,h,bg=bg)

for ri,(_, r) in enumerate(dept.iterrows(),3):
    bg = C["ltgrey"] if ri%2==0 else C["white"]
    dat(ws2,ri,1,r["DEPARTMENT"],align="left",bg=bg)
    for ci,g in enumerate(grades,2):
        gbg = GRADE_LIGHT.get(g,bg) if g!="TOTAL" else C["ltblue"]
        dat(ws2,ri,ci,int(r[g]),fmt="#,##0",bg=gbg,bold=(g=="TOTAL"),fg=C["navy"] if g=="TOTAL" else "000000")

tr = len(dept)+3
ws2.cell(tr,1,"GRAND TOTAL"); ws2.cell(tr,1).font=fn(True,color=C["white"]); ws2.cell(tr,1).fill=fl(C["navy"]); ws2.cell(tr,1).border=border(); ws2.cell(tr,1).alignment=al("left")
for ci,g in enumerate(grades,2):
    dat(ws2,tr,ci,int(dept[g].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)

col_w(ws2,1,36)
for ci in range(2,9): col_w(ws2,ci,10)
ws2.freeze_panes="B3"

# ══════════════════════════════════════════════════════════════════════════════
# S3 — BY STORE
# ══════════════════════════════════════════════════════════════════════════════
ws3 = wb.create_sheet("By_Store"); ws3.sheet_view.showGridLines=False

sto = (df.groupby(["store","store_grade"])
    .agg(articles=("ARTICLE_NAME","nunique"), concepts=("concept_new","nunique"),
         total_req=("store_MRP_req","sum"), allocated=("Final_allocate_qty","sum"))
    .reset_index())
sto["fulfil"]  = sto["allocated"] / sto["total_req"].replace(0,1)
sto["gap"]     = sto["total_req"] - sto["allocated"]
g_ord = {"A+":0,"A":1,"B+":2,"B":3,"C":4,"D":5}
sto["_g"] = sto["store_grade"].map(g_ord)
sto = sto.sort_values(["_g","allocated"],ascending=[True,False]).drop("_g",axis=1).reset_index(drop=True)

title_row(ws3,1,1,8,"Store-Level Allocation Summary")
for ci,h in enumerate(["Store","Grade","Articles","Concepts","Total REQ","Allocated","Gap","Fulfil %"],1):
    hdr(ws3,2,ci,h,bg=C["blue"])

for ri,(_, r) in enumerate(sto.iterrows(),3):
    g=str(r["store_grade"]); bg=GRADE_LIGHT.get(g,C["white"]); dk=GRADE_DARK.get(g,"000000")
    fp=float(r["fulfil"]); gap_bg=C["ltamber"] if float(r["gap"])>0 else C["ltgreen"]
    dat(ws3,ri,1,r["store"],"@","center",bg,dk, bold=True)
    dat(ws3,ri,2,g,"@","center",bg,dk, bold=True)
    dat(ws3,ri,3,int(r["articles"]),fmt="#,##0",bg=bg)
    dat(ws3,ri,4,int(r["concepts"]),fmt="#,##0",bg=bg)
    dat(ws3,ri,5,int(r["total_req"]),fmt="#,##0",bg=bg)
    dat(ws3,ri,6,int(r["allocated"]),"#,##0",bg=bg, bold=True)
    dat(ws3,ri,7,int(r["gap"]),fmt="#,##0",bg=gap_bg)
    fc = C["green"] if fp>=0.9 else C["amber"] if fp>=0.5 else "FF0000"
    dat(ws3,ri,8,round(fp,4),fmt="0.0%",bg=bg,fg=fc)

tr3=len(sto)+3
ws3.cell(tr3,1,"TOTAL"); ws3.cell(tr3,1).font=fn(True,color=C["white"]); ws3.cell(tr3,1).fill=fl(C["navy"]); ws3.cell(tr3,1).border=border(); ws3.cell(tr3,1).alignment=al("center")
dat(ws3,tr3,5,int(sto["total_req"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws3,tr3,6,int(sto["allocated"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws3,tr3,7,int(sto["gap"].sum()),"#,##0",bg=C["ltblue"],fg=C["navy"], bold=True)
dat(ws3,tr3,8,f"=F{tr3}/E{tr3}","0.0%",bg=C["ltblue"],fg=C["navy"], bold=True)

for ci,w in [(1,10),(2,8),(3,10),(4,10),(5,12),(6,12),(7,12),(8,10)]: col_w(ws3,ci,w)
ws3.freeze_panes="A3"

# ══════════════════════════════════════════════════════════════════════════════
# S4 — BY ARTICLE x COLOUR
# ══════════════════════════════════════════════════════════════════════════════
ws4 = wb.create_sheet("By_Article_Colour"); ws4.sheet_view.showGridLines=False

ac = (df.groupby(["DEPARTMENT","ARTICLE_NAME","color"])
    .agg(grc=("grc_qty","first"), concepts=("concept_new","nunique"),
         stores=("store","nunique"), alloc=("Final_allocate_qty","sum"))
    .reset_index().sort_values(["ARTICLE_NAME","alloc"],ascending=[True,False]).reset_index(drop=True))
ac["share"] = ac.groupby("ARTICLE_NAME")["alloc"].transform(lambda x: x/(x.sum() if x.sum()!=0 else 1))

title_row(ws4,1,1,8,"Allocation by Article  x  Colour")
for ci,h in enumerate(["Department","Article","Colour","GRC Qty","Concepts","Stores","Allocated","% of Article"],1):
    hdr(ws4,2,ci,h,bg=C["blue"])

prev=""; art_bg=C["ltblue2"]
for ri,(_, r) in enumerate(ac.iterrows(),3):
    if r["ARTICLE_NAME"]!=prev:
        art_bg=C["ltgreen"] if art_bg==C["ltblue2"] else C["ltblue2"]; prev=r["ARTICLE_NAME"]
    dat(ws4,ri,1,r["DEPARTMENT"],align="left",bg=art_bg)
    dat(ws4,ri,2,r["ARTICLE_NAME"],align="left",bg=art_bg, bold=True)
    dat(ws4,ri,3,r["color"],align="left",bg=art_bg)
    dat(ws4,ri,4,int(r["grc"]),fmt="#,##0",bg=art_bg)
    dat(ws4,ri,5,int(r["concepts"]),fmt="#,##0",bg=art_bg)
    dat(ws4,ri,6,int(r["stores"]),fmt="#,##0",bg=art_bg)
    dat(ws4,ri,7,int(r["alloc"]),"#,##0",bg=art_bg, bold=True)
    dat(ws4,ri,8,round(r["share"],4),fmt="0.0%",bg=art_bg)

for ci,w in [(1,36),(2,22),(3,24),(4,11),(5,10),(6,9),(7,12),(8,14)]: col_w(ws4,ci,w)
ws4.freeze_panes="A3"
ws4.auto_filter.ref=f"A2:H{len(ac)+2}"

# ══════════════════════════════════════════════════════════════════════════════
# S5 — PROCESS EXAMPLE
# ══════════════════════════════════════════════════════════════════════════════
ws5 = wb.create_sheet("Process_Example"); ws5.sheet_view.showGridLines=False

combo = (df[df["Final_allocate_qty"]>0]
    .groupby(["store","ARTICLE_NAME"])
    .agg(rows=("color","count"), total=("Final_allocate_qty","sum"),
         concepts=("concept_new","nunique"), colours=("color","nunique"),
         grade=("store_grade","first"), req=("store_MRP_req","first"))
    .reset_index())
# Try progressively relaxed criteria to find a walkthrough example
for _grade, _cols, _concs in [("A+",3,2),("A+",2,1),("A",2,1),("B+",2,1),(None,1,1)]:
    _mask = (combo["colours"]>=_cols) & (combo["concepts"]>=_concs)
    if _grade:
        _mask &= (combo["grade"]==_grade)
    ex = combo[_mask].sort_values("total",ascending=False)
    if not ex.empty:
        break
if ex.empty:
    ex = combo.sort_values("total",ascending=False)
if ex.empty:
    ws5["A1"] = "No allocation data available for walkthrough."
    print("  [WARN] Walkthrough sheet skipped — no allocated rows found.")
    _skip_walkthrough = True
else:
    top = ex.iloc[0]
    _skip_walkthrough = False

if not _skip_walkthrough:
    ex_df = df[(df["store"]==top.store) & (df["ARTICLE_NAME"]==top.ARTICLE_NAME)].copy()
    title_row(ws5,1,1,15,
        f"PROCESS WALKTHROUGH  —  Store: {top.store}  |  Article: {top.ARTICLE_NAME}  |  Grade: {top.grade}")
    sub_row(ws5,2,1,15,
        f"Dept: {ex_df['DEPARTMENT'].iloc[0] if len(ex_df) else '—'}  |  store_MRP_req: {top.req:,.0f}  |  Concept Cap (A+): 120  |  Total Dispatched: {int(ex_df['Final_allocate_qty'].sum()):,}")
    section(ws5,4,1,15,"STEPS 4-10b: Colour Rank > Contribution > Grade Cap > Hamilton > Concept Cap",bg=C["blue"])

if not _skip_walkthrough:
    proc_hdrs=["Display","Concept","MRP","Colour","GRC Qty","Rank","# Colours",
               "Store REQ","Grade Cap","alloc_n","Contrib %","Grade Norm","Concept Cap","Alloc?","Final Qty"]
    proc_w   =[12,30,8,22,11,8,10,11,11,9,12,12,13,9,11]
    for ci,(h,w) in enumerate(zip(proc_hdrs,proc_w),1):
        hdr(ws5,5,ci,h,bg=C["blue"],wrap=True); col_w(ws5,ci,w)
    ws5.row_dimensions[5].height=40

    prev_c=""; c_bg=C["ltblue2"]
    ex_proc=ex_df[["DISPLAY_TYPE","concept_short","MRP","color","grc_qty","color_rank",
                   "total_colors","store_MRP_req","cap","alloc_n",
                   "contribution_pct","within_grade_norm","concept_cap","allocated","Final_allocate_qty"]].copy()
    for ri,(_, r) in enumerate(ex_proc.iterrows(),6):
        ck=str(r["concept_short"])+str(r["MRP"])
        if ck!=prev_c: c_bg=C["ltgreen"] if c_bg==C["ltblue2"] else C["ltblue2"]; prev_c=ck
        fq=int(r["Final_allocate_qty"]) if pd.notna(r["Final_allocate_qty"]) else 0
        aflag=str(r["allocated"]) if pd.notna(r["allocated"]) else ""
        dat(ws5,ri,1,str(r["DISPLAY_TYPE"]),"@","center",c_bg)
        dat(ws5,ri,2,str(r["concept_short"]),"@","left",c_bg,bold=True)
        dat(ws5,ri,3,int(r["MRP"]),"#,##0","right",c_bg)
        dat(ws5,ri,4,str(r["color"]),"@","left",c_bg)
        dat(ws5,ri,5,int(r["grc_qty"]),"#,##0","right",c_bg)
        dat(ws5,ri,6,int(r["color_rank"]),"#,##0","right",c_bg)
        dat(ws5,ri,7,int(r["total_colors"]),"#,##0","right",c_bg)
        dat(ws5,ri,8,float(r["store_MRP_req"]),"#,##0.0","right",c_bg)
        dat(ws5,ri,9,int(r["cap"]),"#,##0","right",c_bg)
        dat(ws5,ri,10,int(r["alloc_n"]),"#,##0","right",c_bg)
        dat(ws5,ri,11,float(r["contribution_pct"]),"0.0000","right",c_bg)
        dat(ws5,ri,12,float(r["within_grade_norm"]),"0.0000","right",c_bg)
        dat(ws5,ri,13,int(r["concept_cap"]),"#,##0","right",c_bg,C["amber"],bold=True)
        dat(ws5,ri,14,aflag,"@","center",C["ltgreen"] if aflag=="Y" else C["ltgrey"],
            C["green"] if aflag=="Y" else C["grey"])
        fq_bg=C["ltgrey"] if fq==0 else C["ltgreen"]
        dat(ws5,ri,15,fq,"#,##0","right",fq_bg,C["green"] if fq>0 else C["grey"],bold=(fq>0))

    last=6+len(ex_proc)

    # Concept totals check
    section(ws5,last+1,1,7,"STEP 10b CHECK: Per-concept total vs concept cap (A+ = 120)",bg=C["green"])
    conc_tot=(ex_df.groupby(["concept_short","MRP","DISPLAY_TYPE"])
        .agg(colours=("color","count"),cap=("concept_cap","first"),total=("Final_allocate_qty","sum"))
        .reset_index().sort_values("total",ascending=False).reset_index(drop=True))
    conc_tot["at_cap"]=conc_tot["total"]>=conc_tot["cap"]
    for ci,h in enumerate(["Concept","MRP","Display","# Colours","Concept Cap","Total","At Cap?"],1):
        hdr(ws5,last+2,ci,h,bg=C["green"])
    for ri,(_, r) in enumerate(conc_tot.iterrows(),last+3):
        bg=C["ltamber"] if r["at_cap"] else C["ltgreen"]
        dat(ws5,ri,1,r["concept_short"],align="left",bg=bg, bold=True)
        dat(ws5,ri,2,int(r["MRP"]),"#,##0","right",bg)
        dat(ws5,ri,3,r["DISPLAY_TYPE"],align="center",bg=bg)
        dat(ws5,ri,4,int(r["colours"]),"#,##0","right",bg)
        dat(ws5,ri,5,int(r["cap"]),"#,##0","right",bg,C["amber"], bold=True)
        dat(ws5,ri,6,int(r["total"]),"#,##0","right",bg, bold=True)
        dat(ws5,ri,7,"CAPPED" if r["at_cap"] else "within cap","@","center",bg,
            C["amber"] if r["at_cap"] else C["green"])

    last2=last+3+len(conc_tot)

    # Demand cap check
    section(ws5,last2+1,1,5,"STEP 10c CHECK: Cross-concept demand cap vs store_MRP_req",bg=C["amber"])
    mrp_t=(ex_df.groupby("MRP").agg(req=("store_MRP_req","first"),alloc=("Final_allocate_qty","sum")).reset_index())
    mrp_t["gap"]=mrp_t["req"]-mrp_t["alloc"]
    mrp_t["ok"]=mrp_t["alloc"]<=mrp_t["req"]
    for ci,h in enumerate(["MRP","Store REQ","Dispatched","Gap","Status"],1):
        hdr(ws5,last2+2,ci,h,bg=C["amber"])
    for ri,(_, r) in enumerate(mrp_t.iterrows(),last2+3):
        over=not r["ok"]; bg=C["ltamber"] if over else C["ltgreen"]
        dat(ws5,ri,1,int(r["MRP"]),"#,##0","right",bg, bold=True)
        dat(ws5,ri,2,float(r["req"]),"#,##0.0","right",bg)
        dat(ws5,ri,3,int(r["alloc"]),"#,##0","right",bg,C["amber"] if over else C["green"], bold=True)
        dat(ws5,ri,4,float(r["gap"]),"#,##0.0","right",bg)
        dat(ws5,ri,5,"OVER" if over else "OK — within demand","@","center",bg,
            C["amber"] if over else C["green"])

    ws5.freeze_panes="A6"

# ══════════════════════════════════════════════════════════════════════════════
# S6 — FULL DETAIL
# ══════════════════════════════════════════════════════════════════════════════
ws6 = wb.create_sheet("Full_Detail"); ws6.sheet_view.showGridLines=False

out_cols=["store","store_grade","DEPARTMENT","DISPLAY_TYPE","ARTICLE_NAME","MRP","SZ_GRP",
          "concept_short","color","grc_qty","color_rank","total_colors",
          "store_MRP_req","cap","alloc_n","contribution_pct","within_grade_norm",
          "concept_cap","Final_allocate_qty"]
labels=["Store","Grade","Department","Display","Article","MRP","Size Group","Concept","Colour",
        "GRC Qty","Colour Rank","# Colours","Store REQ","Grade Cap","alloc_n",
        "Contrib %","Grade Norm","Concept Cap","Final Qty"]
widths=[9,7,34,12,22,8,10,32,22,10,11,11,11,10,9,12,12,12,11]
fmts=[None,None,None,None,None,"#,##0",None,None,None,"#,##0","#,##0","#,##0",
      "#,##0.0","#,##0","#,##0","0.0000","0.0000","#,##0","#,##0"]

title_row(ws6,1,1,19,
    f"Full Allocation Detail  —  {len(df):,} rows  |  Run: {RUN_DATE}  |  Source: {csv_path.name}")

for ci,(h,w) in enumerate(zip(labels,widths),1):
    hdr(ws6,2,ci,h,bg=C["blue"],wrap=True); col_w(ws6,ci,w)
ws6.row_dimensions[2].height=36

detail=(df[out_cols]
    .sort_values(["DEPARTMENT","ARTICLE_NAME","store_grade","store","color_rank"])
    .reset_index(drop=True))

# ── Fast bulk write — append() is ~30× faster than cell-by-cell ──
# Convert the whole dataframe to Python-native values in one shot
_nan = float("nan")
for row_vals in detail.itertuples(index=False, name=None):
    ws6.append([
        ("" if (isinstance(v, float) and v != v) else  # NaN check
         (int(v) if isinstance(v, float) and v == int(v) else v))
        for v in row_vals
    ])

# Apply number formats column-by-column (one pass per formatted column)
_fmt_cols = [(ci, fmt) for ci, fmt in enumerate(fmts, 1) if fmt]
n_rows = len(detail)
for ci, fmt in _fmt_cols:
    for cell in ws6.iter_rows(min_row=3, max_row=2 + n_rows,
                               min_col=ci, max_col=ci):
        cell[0].number_format = fmt

ws6.freeze_panes="A3"
ws6.auto_filter.ref=f"A2:R{len(detail)+2}"

# ── Save ──────────────────────────────────────────────────────────────────────
out_path = OUTPUT_DIR / f"AW26_Allocation_Summary_{dt}.xlsx"
wb.save(out_path)
elapsed = (datetime.now()-start).seconds
print(f"  Saved  -> {out_path.name}  ({out_path.stat().st_size//1024:,} KB)")
print(f"Done in {elapsed}s")