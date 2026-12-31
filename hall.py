from PIL import Image
import io, math, re, json, pathlib

def groups(vals,gap=1):
    out=[]
    for v in vals:
        if not out or v-out[-1][-1]>gap:out.append([])
        out[-1].append(v)
    return out

def blobs(im,rect,test):
    a,b,c,d=rect
    px=im.load()
    pts={(x,y) for x in range(a,c) for y in range(b,d) if test(*px[x,y])}
    found=[]
    while pts:
        stack=[pts.pop()]
        for x,y in stack:
            for i in range(x-1,x+2):
                for j in range(y-1,y+2):
                    if (i,j) in pts:pts.remove((i,j));stack.append((i,j))
        if len(stack)<6:continue
        xs,ys=zip(*stack)
        found.append(((min(xs)+max(xs))/2,(min(ys)+max(ys))/2,max(xs)-min(xs)+1,max(ys)-min(ys)+1,len(xs)))
    return sorted(found)

def read(sheets,W,H):
    m,e,f=[sheets[n] for n in ('M-101','E-101','F-101')]
    px=m.load()
    # longest bottom wall on the mechanical plan
    lines=[(sum(px[x,y][0]<130 for x in range(240,1020)),y) for y in range(640,810)]
    bottom=max(lines)[1]
    wall=[x for x in range(240,1020) if px[x,bottom][0]<130 and 260<x<995]
    left,right=min(wall),max(wall)
    scale=(right-left)/W
    bounds=(left-3,round(bottom-H*scale)-4,right+4,bottom+3)
    def coord(x,y):return ((x-left)/scale,(bottom-y)/scale)
    def objects(im,test,mn,mx):
        return [(*coord(x,y),w,h,n) for x,y,w,h,n in blobs(im,bounds,test) if mn<=w<=mx and h>=mn]
    cols=objects(m,lambda r,g,b:80<=r<=102 and b-r>=10 and b<130,10,22)
    heads=objects(f,lambda r,g,b:r>140 and r-g>65 and r-b>65,5,15)
    pdus=objects(e,lambda r,g,b:r>210 and r-g>=16 and g-b>=13,9,26)
    green=objects(m,lambda r,g,b:g-r>=10 and g>=190 and b<234,4,40)
    # Use mechanical plan for row bands, fire plan for uninterrupted bay outlines.
    bands=groups([y for y in range(bounds[1],bottom) if sum(px[x,y]==(245,247,249) for x in range(left,right))>100],2)
    rows=[]
    for band in reversed(bands):
        if len(band)<10:continue
        cy=(band[0]+band[-1])/2
        depth=min([1070,1200],key=lambda d:abs(d*scale-(band[-1]-band[0]+3)))
        y=coord(left,cy)[1]
        strokes=[x for x in range(left+25,right-20) if sum(px[x,j][0]<196 and px[x,j][2]<210 for j in band)>len(band)*.55]
        xs=[(g[0]+g[-1])/2 for g in groups(strokes,2)]
        bays=[]
        for a,b in zip(xs,xs[1:]):
            if not 12<=b-a<=24:continue
            x=round(coord(a,cy)[0]/200)*200
            w=800 if b-a>18 else 600
            pixels=[px[i,j] for i in range(int(a)+3,int(b)-2) for j in band]
            if sum(r<251 and g!=r for r,g,t in pixels)<len(pixels)*.37:continue
            kind='crah' if sum(g-r>12 for r,g,t in pixels)>35 else 'rack'
            bays.append((x,w,kind))
        rows.append((y,depth,bays))
    return dict(cols=cols,heads=heads,pdus=pdus,green=green,rows=rows,wall=(left,right,bottom))

def design(sheets,W,H,params):
    a=read(sheets,W,H)
    elements=[]
    def put(k,x,y,z,w,d,h,row='',rev=False):
        assert min(w,d,h)>0
        elements.append((k,x,y,z,w,d,h,row,rev))
    def size(key,default,lo,hi):
        try: v=float(params.get(key))
        except (ValueError,TypeError):return default
        return v if lo<=v<=hi else default
    ceiling=size('soffit',3600,2800,5000)
    floor=size('floor_depth',600,550,1300)
    cols=[(round(x/150)*150,round(y/150)*150) for x,y,*_ in a['cols']]
    room=[(0,0),(W,0)]
    left,right,bottom=a['wall']
    scale=(right-left)/W
    px=sheets['M-101'].load()
    edge=max(y for y in range(int(H*.45),H,100) if any(px[x,bottom-round(y*scale)][0]<90 for x in range(right-2,right+2)))
    if H-edge>800:
        line=bottom-round((H-1000)*scale)
        corner=max(x for x in range(left+50,right-3) if px[x,line][0]<100)
        cut=round((corner-left)/scale/600)*600
        room.extend([(W,round(edge/600)*600),(cut,round(edge/600)*600),(cut,H)])
    else:room.append((W,H))
    room.append((0,H))
    put('floor',0,0,-35,W,H,35)
    for x,y in cols:put('column',x,y,0,600,600,ceiling)
    for g in groups(sorted(x for x,y,*_ in a['green'] if y<1100),1200):
        put('crah',round(sum(g)/len(g)/600)*600,450,0,1200,900,2000)
    rows=[]
    for i,(measure,d,bays) in enumerate(a['rows']):
        row=chr(65+i)
        y=round(measure/600)*600-(1200-d)/2
        if rows:
            last,ld,_=rows[-1]
            expected=last+(ld+d)/2+(1200 if i%2==0 else 1800)
            if abs(expected-measure)<90:y=expected
        rev=i%2==0
        # Recover any title-obscured west bays from aligned rows and CRAH hatch.
        first=min(b[0][0] for _,_,b in a['rows'] if b)
        if bays[0][0]>first:
            for start in range(first,min(bays[-1][0],first+4800),600):
                if any(x<=start<x+w for x,w,t in bays):continue
                green=any(abs(gx-start-300)<300 and abs(gy-y)<600 for gx,gy,*_ in a['green'])
                bays.append((start,600,'crah' if green else 'rack'))
            bays.sort()
        # A vertical grid line can hide the edge between adjacent cabinets.
        for j,(x,w,t) in enumerate(bays[:-1]):
            gap=bays[j+1][0]-x-w
            if gap==200 and t=='rack':
                bays[j]=(x,800,t)
            if gap==600:
                u=round(left+(x+w+300)*scale)
                v=round(bottom-y*scale)
                if sum(px[u+dx,v+dy]==(245,247,249) for dx in range(-4,5) for dy in range(-8,9))>50:
                    bays.append((x+w,600,'rack'))
        bays.sort()
        for x,w,t in bays:
            if any(abs(x+w/2-u)<(w+600)/2 and abs(y-v)<(d+600)/2 for u,v in cols):continue
            put(t,x+w/2,y,0,w,d,2000,row,rev)
        end=max(x+w for x,w,t in bays)
        rows.append((y,d,end))
        xs=[x for x,yp,*_ in a['pdus'] if abs(yp-y)<1000]
        xc=max(end+450,round(((sum(xs)/len(xs) if xs else end+1500)-381)/600)*600+381)
        put('pdu',xc,y+(813-d)/2 if rev else y+(d-813)/2,0,762,813,1959,row,rev)
        if i and rev:
            ay=(last+ld/2+y-d/2)/2
            breaks=sorted([(u-320,u+320) for u,v in cols if abs(v-ay)<1050 and first<u<end])
            gaps=[(x+w,bays[j+1][0]) for j,(x,w,_) in enumerate(bays[:-1]) if bays[j+1][0]-x-w>=1000]
            start=first
            for lo,hi in sorted(breaks+gaps)+[(end,end)]:
                if lo-start>120:put('roof',(lo+start)/2,ay,2000,lo-start,y-d/2-last-ld/2+200,55.5)
                start=max(start,hi)
    for x,y,w,h,n in a['heads']:
        z=1975 if n>=60 else ceiling-25
        if n>95:put('head',round(x/500)*500,round(y/500)*500,ceiling-25,30,30,25)
        put('head',round(x),round(y),z,30,30,25)
    # Radial branches shared by adjacent rows. Supply spines touch branch ends.
    clear=ceiling-25-460-2600
    for k,sw,sh,trunk,shift,z in [
        ('tray',683,127,450,-400,2670 if clear>=500 else -115),
        ('bus',128,147,1350,410,-floor+90),
        ('chw',165.1,165.1,950,0,2870 if clear>=500 else -290)]:
        branches=[]
        for i in range(0,len(rows),2):
            pair=rows[i:i+2]
            avg=sum(r[0] for r in pair)/len(pair)
            options=[avg+dy for dy in range(-900,901,25) if all(abs(avg+dy-v)>sw/2+310 for u,v in cols)]
            by=min(options,key=lambda t:abs(t-avg-shift))
            end=max(r[2] for r in pair)
            branches.append((by,end))
        if k=='chw':branches.append((450,W-1200))
        lo=min(y for y,_ in branches)-sw/2
        hi=max(max(y for y,_ in branches)+sw/2,rows[-1][0]+1200)
        put(k,trunk,(lo+hi)/2,z-sh/2,sw,hi-lo,sh)
        for by,end in branches:
            start=trunk+sw/2
            put(k,(start+end)/2,by,z-sh/2,end-start,sw,sh)
    # Resolve overlaps before serialisation; equipment against risers, sprinklers or supports.
    for i,(k,x,y,z,w,d,h,*_) in enumerate(elements):
        for t,u,v,l,r,q,b,*_ in elements[:i]:
            if abs(x-u)<(w+r)/2-1 and abs(y-v)<(d+q)/2-1 and min(z+h,l+b)-max(z,l)>1:
                raise ValueError(str((elements[i],(t,u,v,l,r,q,b))))
    return elements,(room,ceiling)

def script(elements,room):
    return pathlib.Path(__file__).with_name('writer.py').read_text()+'\nwrite('+repr(elements)+','+repr(room)+')\n'

async def build(s,ask):
    sheets={}
    for n in ['M-101','F-101','E-101','A-602']:
        sheets[n]=Image.open(io.BytesIO(await s.read_file('input/'+n+'.png'))).convert('RGB')
    W,H=[int(v)*1000 for v in re.search(r'(\d+)\s*[^0-9\s]+\s*(\d+) m',s.instruction).groups()]
    params=await ask('Read GENERAL CONSTRUCTION DATA. Return positive numbers in mm: {"soffit": ceiling slab soffit elevation, "floor_depth": absolute top of structural slab depth}.',sheets['A-602'].crop((150,335,1360,535)))
    elements,room=design(sheets,W,H,params)
    src=script(elements,room)
    await s.write_file('output/solution.py',src)
    check=await s.exec("""python output/solution.py /tmp/check.ifc && python - <<'END'
import ifcopenshell as f, ifcopenshell.validate as v
m=f.open('/tmp/check.ifc')
logger=v.json_logger()
v.validate(m, logger, express_rules=True)
assert not logger.statements,str(logger.statements[:1])
print(len(m.by_type('IfcElement')))
END""",280)
    await s.log('IFC check '+str(check)[:500])
    if check['exit_code']!=0:raise RuntimeError(str(check)[:500])
    return 'Generated and EXPRESS-validated coordination script. Element count: '+str(len(elements))
