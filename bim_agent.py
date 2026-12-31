import base64, io, json, re, math, uuid
from PIL import Image
async def solve(s, client, model):
    async def ask(prompt, pic=None, limit=450):
        items=[dict(type='text',text=prompt+' Return only one JSON object without markdown.')]
        if pic:
            buf=io.BytesIO()
            pic.save(buf,format='PNG')
            items.append(dict(type='image_url',image_url=dict(url='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode())))
        for _ in range(2):
            r=await client.chat.completions.create(model=model,messages=[dict(role='user',content=items)],temperature=0,max_tokens=limit)
            if r.usage: await s.usage(model,r.usage.prompt_tokens,r.usage.completion_tokens,0)
            a=r.choices[0].message.content or ''
            try:
                obj=json.loads(a[a.index('{'):a.rindex('}')+1])
                await s.log('CAD parameters '+str(obj)[:600])
                return obj
            except ValueError: pass
        return {}
    if 'DCD_Networks' in s.instruction:
        data=json.loads(await s.read_file('agent_view.json'))
        path=data['protocol']['deliverable']
        raw=(await s.read_file(path)).decode()
        params=await ask(data['brief_document']+'\nExtract numeric design limits in metres as {"setback":number,"hazard_separation":number,"access_distance":number,"max_height":number,"retention_percent":number}. Use strictest current rules.')
        result=site(data,raw,params)
        assert result.count('=IFCBUILDING(')>=len(data['program'])
        await s.write_file(path,result)
        assert (await s.read_file(path)).decode()==result
        return 'Generated IFC4 site, building solids, storeys and phased networks. Blind compliance unverified.'
    if 'output/solution.py' in s.instruction and 'busway' in s.instruction:
        from hall import build
        return await build(s,ask)

def site(data,raw,p):
    def val(k,a,b,d):
        try: v=float(p[k])
        except (KeyError,TypeError,ValueError):return d
        return v if a<=v<=b else d
    setback=val('setback',5,40,20)+1
    gap=val('hazard_separation',10,50,30)+1
    dist=val('access_distance',8,25,15)
    floor=min(4.5,val('max_height',9,50,12)/2)
    site=data['site']
    W,H=map(max,zip(*site['parcel']))
    zones=sorted(site['exclusions'],key=lambda z:min(x for x,y in z['polygon']))
    L,R=zones[0],zones[-1]
    mid=(max(x for x,y in L['polygon'])+L['buffer_m']+min(x for x,y in R['polygon'])-R['buffer_m'])/2
    prog=data['program']
    items={v['type']:v for v in prog}
    rooms=sorted([v for v in prog if v['type']=='data_hall'],key=lambda v:v['phase'])
    rect={}
    def put(v,x,y,w,h): rect[v['id']]=(x,y,w,h)
    def area(k):return items[k]['min_area_m2']+1
    # Fit the halls against the left wing of a longitudinal spine.
    east=mid-10
    for i,v in enumerate(rooms):
        edge=[min,max][bool(i)](y for x,y in L['polygon'])
        y0,y1=(edge+L['buffer_m']+1,H-setback) if i else (setback,edge-L['buffer_m']-1)
        h=min(y1-y0,math.sqrt(v['min_area_m2']))
        w=math.ceil((v['min_area_m2']+1)/h)
        put(v,east-w,y0,w,h)
    sub=items['substation']
    north=max(y for x,y in R['polygon'])+R['buffer_m']+2
    west=mid+10
    def box(k,x,y):
        a=math.ceil(math.sqrt(area(k)))
        put(items[k],x,y,a,math.ceil(area(k)/a))
        return rect[items[k]['id']]
    x,y,w,h=box('substation',west+10,north)
    cx,cy,cw,ch=box('cooling_plant',west,north+h+18)
    gy=north+h+18
    gx=max(east+gap,max(cx+cw,x+w)+gap)
    _,_,gw,gh=box('generator_yard',gx,gy)
    berm=items['berm']
    put(berm,mid+5,gy-8,gx+gw-mid-5,max(ch,gh)+10)
    basin=items['stormwater_retention']
    A=max(area(basin['type']),sum(w*h for x,y,w,h in rect.values())*val('retention_percent',5,30,15)/100*1.45)
    put(basin,2,2,math.ceil(A/60),60)
    nets=[]; edges=[]; nodes=list(rect)+['UTILITY']
    def net(k,pts,phase=1,**kw):
        name=k+str(len(nets))
        nets.append(dict(id=name,type=k,geom=pts,phase=phase,**kw))
        return name
    ry=gy-13
    net('road',[[mid,0],[mid,ry],[gx,ry]],width_m=8)
    if rect[rooms[-1]['id']][1]+dist>ry+1:net('road',[[mid,ry],[mid,rect[rooms[-1]['id']][1]+dist]],2,width_m=8)
    def wire(u,v,k,a,b,phase):
        edges.append(dict(u=u,v=v,type=k,via=net('mv_power',[a,b],phase)))
    wire('UTILITY',sub['id'],'utility_feed',site['utility_entries'][0]['point'],[x+w,y+h/2],1)
    for v in rooms:
        a,b,c,d=rect[v['id']]
        wire(sub['id'],v['id'],'power_feed',[x,min(y+h,max(y,b+d/2))],[a+c,min(b+d,max(b,y+h/2))],v['phase'])
    payload=json.dumps(dict(networks=nets,graph=dict(nodes=nodes,edges=edges)),separators=(',',':'))
    raw=re.sub(r"IFC(?:LABEL|TEXT)\('\{.*?\}'\)","IFCTEXT('"+payload+"')",raw)
    def ref(k):return re.search(r'(#\d+)='+k+r'\(',raw)[1]
    ctx=ref('IFCGEOMETRICREPRESENTATIONCONTEXT')
    origin=ref('IFCAXIS2PLACEMENT3D')
    sid=ref('IFCSITE')
    n=max(map(int,re.findall(r'#(\d+)=',raw)))
    lines=[]
    def add(t,*args):
        r='#'+str(n+len(lines)+1)
        lines.append(r+'=IFC'+t+'('+','.join(args)+');')
        return r
    def guid():return "'"+('%022x'%(len(lines)+1))+"'"
    def group(rs):return '('+','.join(rs)+')'
    def num(x):return str(round(float(x),5))
    def agg(a,bs):add('RELAGGREGATES',guid(),'$','$','$',a,group(bs))
    up=add('DIRECTION','(0.,0.,1.)')
    buildings=[]
    for v in prog:
        k=v['id'];x,y,w,h=rect[k]
        count=math.ceil(v.get('min_gfa_m2',0)/(w*h))
        z=0 if v is not basin else -0.3
        height=0.3 if z else floor*count if count else 10 if v is berm else 5
        place=origin if not z else add('AXIS2PLACEMENT3D',add('CARTESIANPOINT','(0.,0.,-0.3)'),'$','$')
        loop=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
        if v is berm:
            thickness=min(4,math.ceil(area(v['type'])/(w+h-4))+1)
            loop=[(x,y),(x+w,y),(x+w,y+thickness),(x+thickness,y+thickness),(x+thickness,y+h),(x,y+h)]
        pts=[add('CARTESIANPOINT',group([num(a),num(b)])) for a,b in loop]
        poly=add('POLYLINE',group(pts+pts[:1]))
        solid=add('EXTRUDEDAREASOLID',add('ARBITRARYCLOSEDPROFILEDEF','.AREA.','$',poly),place,up,num(height))
        shape=add('SHAPEREPRESENTATION',ctx,"'Body'","'SweptSolid'",group([solid]))
        rep=add('PRODUCTDEFINITIONSHAPE','$','$',group([shape]))
        b=add('BUILDING',guid(),'$',repr(k),'$','$','$',rep,'$','$','$','$','$')
        buildings.append(b)
        props={'LayoutId':'IFCTEXT('+repr(k)+')','LayoutType':'IFCTEXT('+repr(v['type'])+')','Phase':'IFCINTEGER(%d)'%v['phase']}
        if count:
            props['GrossFloorAreaM2']='IFCREAL('+num(w*h*count)+')'
            agg(b,[add('BUILDINGSTOREY',guid(),'$',repr(k+str(i)),'$','$','$','$','$','$',num(i*floor)) for i in range(count)])
        pr=[add('PROPERTYSINGLEVALUE',repr(key),'$',value,'$') for key,value in props.items()]
        ps=add('PROPERTYSET',guid(),"$","'DCD_Layout'","$",group(pr))
        add('RELDEFINESBYPROPERTIES',guid(),'$','$','$',group([b]),ps)
    agg(sid,buildings)
    return raw[:raw.rindex('ENDSEC;')]+'\n'.join(lines)+'\nENDSEC;\nEND-ISO-10303-21;\n'
