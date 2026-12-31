# IFC4 millimetre authoring, no drawing access in generated script.
import sys, ifcopenshell as ifc
from ifcopenshell.guid import compress
def write(elements,room):
    f=ifc.file(schema="IFC4")
    new=f.create_entity
    def root(t,name,**kw):
        return new('Ifc'+t,GlobalId=compress('%032x'%next(seq)),Name=name,**kw)
    seq=iter(range(1,100000))
    def point(*xs):return new('IfcCartesianPoint',tuple(map(float,xs)))
    def direction(*xs):return new('IfcDirection',tuple(map(float,xs)))
    up=direction(0,0,1)
    north=direction(1,0,0)
    south=direction(-1,0,0)
    def axis(x=0,y=0,z=0,rev=False):return new('IfcAxis2Placement3D',point(x,y,z),up,south if rev else north)
    origin=axis()
    def location(*a):return new('IfcLocalPlacement',None,axis(*a))
    ctx=new('IfcGeometricRepresentationContext',None,'Model',3,1.e-6,origin,None)
    units=new('IfcUnitAssignment',[new('IfcSIUnit',None,'LENGTHUNIT','MILLI','METRE')])
    parent=root('Project','Coordination',RepresentationContexts=[ctx],UnitsInContext=units)
    for typ in ['Site','Building','BuildingStorey','Space']:
        item=root(typ,typ,ObjectPlacement=location(),CompositionType='ELEMENT')
        root('RelAggregates',None,RelatingObject=parent,RelatedObjects=[item])
        parent=item
        if typ=='BuildingStorey':storey=item;item.Elevation=0.
    def shape(loop,h):
        pts=[point(x,y) for x,y in loop]
        profile=new('IfcArbitraryClosedProfileDef','AREA',None,new('IfcPolyline',pts+pts[:1]))
        solid=new('IfcExtrudedAreaSolid',profile,origin,up,float(h))
        rep=new('IfcShapeRepresentation',ctx,'Body','SweptSolid',[solid])
        return new('IfcProductDefinitionShape',None,None,[rep])
    parent.Representation=shape(*room)
    types={'rack':('Furniture','USERDEFINED','Rack'),'crah':('UnitaryEquipment','AIRCONDITIONINGUNIT','Cooling'),'pdu':('ElectricDistributionBoard','DISTRIBUTIONBOARD','Power'),'tray':('CableCarrierSegment','CABLETRAYSEGMENT','Route'),'bus':('CableSegment','BUSBARSEGMENT','Route'),'chw':('PipeSegment','RIGIDSEGMENT','Route'),'head':('FireSuppressionTerminal','SPRINKLER',None),'floor':('Covering','FLOORING',None),'roof':('Covering','CLADDING',None),'column':('Column','COLUMN',None)}
    products=[]
    for i,(kind,x,y,z,w,d,h,row,rev) in enumerate(elements):
        t,pt,group=types[kind]
        name=kind.upper()+'-'+row+'-'+str(i+1)
        poly=[(-w/2,-d/2),(w/2,-d/2),(w/2,d/2),(-w/2,d/2)]
        rep=shape(room[0] if kind=='floor' else poly,h)
        item=root(t,name,ObjectPlacement=location(x,y,z,rev),Representation=rep,PredefinedType=pt)
        products.append(item)
        if kind=='rack':item.ObjectType='Rack'
        if group:
            info={'WidthMM':w,'DepthMM':d,'HeightMM':h}
            if group=='Route':info.update(Service=kind,ElevationMM=z+h/2,LengthMM=max(w,d))
            else:info.update(RowId=row,FacingDirection='SOUTH' if rev else 'NORTH')
            if kind=='rack':info.update(RackUnits=42,PowerKW=8.)
            props=[new('IfcPropertySingleValue',k,None,new('IfcLabel',v) if isinstance(v,str) else new('IfcReal',float(v)),None) for k,v in info.items()]
            ps=root('PropertySet','Pset_DCM_'+group,HasProperties=props)
            root('RelDefinesByProperties',None,RelatedObjects=[item],RelatingPropertyDefinition=ps)
    root('RelContainedInSpatialStructure',None,RelatedElements=products,RelatingStructure=storey)
    f.write(sys.argv[1] if len(sys.argv)>1 else 'output/model.ifc')
