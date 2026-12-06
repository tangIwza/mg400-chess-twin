using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using SolidWorks.Interop.sldworks;

// Build native, sketch-based SOLIDWORKS geometry in robot User 0 axes.
// All design dimensions and placements here are in mm. Only COM receives metres.
public static class SolidWorksTask
{
    const string Templates = @"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2024\templates";
    static readonly string[] Parts = {"pawn","knight","bishop","rook","queen","king","board","rack","clock"};
    static readonly double[] Heights = {22,28,30,26,35,38,6,5,30};
    const int Ivory = 0xE7DBC0, Ebony = 0x343D42, Timber = 0x81583D, Brass = 0xB99053;

    static double[] Colour(int rgb)
    {
        return new double[] {((rgb >> 16) & 255)/255.0, ((rgb >> 8) & 255)/255.0,
            (rgb & 255)/255.0, .3,.72,.25,.16,0,0};
    }

    class Sketch
    {
        readonly IModelDoc2 doc;
        readonly ISketchManager manager;
        readonly ISketch sketch;
        readonly double[] transform;
        public Sketch(IModelDoc2 document, string plane)
        {
            doc = document;
            doc.ClearSelection2(true);
            if (!doc.Extension.SelectByID2(plane, "PLANE",0,0,0,false,0,null,0))
                throw new Exception("Could not select " + plane);
            manager = doc.SketchManager;
            manager.InsertSketch(true);
            sketch = (ISketch)manager.ActiveSketch;
            transform = (double[])((IMathTransform)sketch.ModelToSketchTransform).ArrayData;
            manager.AddToDB = true;
        }
        public double[] Local(double x, double y, double z)
        {
            return Enumerable.Range(0,3).Select(i =>
                (x*transform[i]+y*transform[i+3]+z*transform[i+6])*transform[12]/1000.0+transform[9+i]).ToArray();
        }
        public void Circle(double x,double y,double radius)
        {
            var p=Local(x,y,0);
            if (manager.CreateCircleByRadius(p[0],p[1],0,radius/1000.0)==null)
                throw new Exception("Circle failed.");
        }
        public void Rect(double xmin,double ymin,double xmax,double ymax)
        {
            var a=Local(xmin,ymin,0); var b=Local(xmax,ymax,0);
            manager.CreateCornerRectangle(a[0],a[1],0,b[0],b[1],0);
        }
        public ISketchSegment Segment(double[] a,double[] b)
        {
            if(a.Length!=3 || b.Length!=3) throw new Exception("XYZ required");
            var p=Local(a[0],a[1],a[2]); var q=Local(b[0],b[1],b[2]);
            var line=(ISketchSegment)manager.CreateLine(p[0],p[1],0,q[0],q[1],0);
            if(line==null) throw new Exception("Line failed.");
            return line;
        }
        public void Polygon(List<double[]> pts)
        {
            for(int i=0;i<pts.Count;i++) Segment(pts[i],pts[(i+1)%pts.Count]);
        }
        public IFeature FinishSketch()
        {
            manager.AddToDB = false;
            IFeature feature=(IFeature)sketch;
            manager.InsertSketch(true);
            doc.ClearSelection2(true);
            if(!feature.Select2(false,0)) throw new Exception("Could not select profile.");
            return feature;
        }
        public void Extrude(string name, double[] from,double[] to, int colour)
        {
            var a=Local(from[0],from[1],from[2]); var b=Local(to[0],to[1],to[2]);
            FinishSketch();
            double start=Math.Min(a[2],b[2]), depth=Math.Abs(a[2]-b[2]);
            IFeature f=(IFeature)doc.FeatureManager.FeatureExtrusion3(true,false,false,0,0,depth,0,
                false,false,false,false,0,0,false,false,false,false,true,true,true,
                Math.Abs(start)>1e-9?3:0,Math.Abs(start),start<0);
            CheckFeature(f,name,colour);
        }
        public void Revolve(string name, ISketchSegment axis)
        {
            FinishSketch();
            ISelectData data=(ISelectData)((ISelectionMgr)doc.SelectionManager).CreateSelectData();
            data.Mark=16;
            if(!axis.Select4(true,(SelectData)data)) throw new Exception("Could not select revolution axis.");
            IFeature f=(IFeature)doc.FeatureManager.FeatureRevolve2(true,true,false,false,false,false,
                0,0,2*Math.PI,0,false,false,0,0,0,0,0,true,true,true);
            CheckFeature(f,name,-1);
        }
        static void CheckFeature(IFeature feat, string name,int colour)
        {
            if(feat==null) throw new Exception("Failed to create " + name);
            bool warning;
            int status=feat.GetErrorCode2(out warning);
            if(status!=0 && !warning) throw new Exception(name+" has feature error "+status);
            feat.Name=name;
            if(colour>=0) feat.SetMaterialPropertyValues2(Colour(colour),1,null);
        }
    }
    static double[] Xyz(double x,double y,double z) { return new[]{x,y,z}; }
    static void Up(IModelDoc2 d,string name,double z0,double z1,int colour,Action<Sketch> profile)
    {
        var s=new Sketch(d,"Front Plane"); profile(s);
        s.Extrude(name,Xyz(0,0,z0),Xyz(0,0,z1),colour);
    }
    static void Turn(IModelDoc2 d,string name,double[,] rz)
    {
        var s=new Sketch(d,"Top Plane");
        var pts=new List<double[]>(); int last=rz.GetLength(0)-1;
        for(int i=0;i<=last;i++) pts.Add(Xyz(rz[i,0],0,rz[i,1]));
        var low=Xyz(0,0,rz[0,1]); var high=Xyz(0,0,rz[last,1]);
        s.Segment(low,pts[0]);
        for(int i=1;i<pts.Count;i++) s.Segment(pts[i-1],pts[i]);
        s.Segment(pts[last],high); var axis=s.Segment(high,low);
        s.Revolve(name,axis);
    }
    static void Piece(IModelDoc2 doc,string name,double height)
    {
        // Each closed radius/height contour includes its planar suction surface.
        switch(name)
        {
            case "pawn":
                Turn(doc,"Beaded pawn with flat suction crown",new double[,]{
                    {10,0},{11,1},{11,3},{9.5,4.1},{8.5,5},{7,6},{5.3,8.4},{4.8,10.3},{6,11.8},
                    {7.4,12.6},{7.4,13.5},{5.8,14.2},{6.6,15},{8.1,16.5},{9.1,18.5},{9.3,20.3},{9,22}});
                break;
            case "knight":
                Turn(doc,"Knight plinth", new double[,]{{10,0},{11,1},{11,3},{9.2,4.2},{8.5,5},{9,5.8},{9,7}});
                var horse=new Sketch(doc,"Top Plane");
                double[,] outline={{-7,6},{6,6},{5.5,9},{2,12},{1.6,14.6},{5.5,14.3},{8.7,15.8},{9.1,18},
                    {7.7,19.6},{4.3,21.2},{1.5,24.2},{-1.6,25.2},{-3.1,26.5},{-4.1,24.9},{-6,26},
                    {-6.4,22},{-8.2,20.5},{-7.5,20.2},{-9,18},{-8.3,17.7},{-9.3,15.3},{-8.5,15},{-8.5,12},{-7,10}};
                var body=new List<double[]>();
                for(int i=0;i<outline.GetLength(0);i++) body.Add(Xyz(outline[i,0],0,outline[i,1]));
                horse.Polygon(body);
                horse.Extrude("Profiled horse head and mane",Xyz(0,-3.7,0),Xyz(0,3.7,0),-1);
                Up(doc,"Knight suction cap",25.1,28,-1,s=>s.Circle(0,0,9));
                break;
            case "bishop":
                Turn(doc,"Mitre on waisted bishop stem",new double[,]{{10,0},{11,1},{11,3},{9.6,4},{9.1,5.2},
                    {7.6,6.2},{6.3,7},{4.5,12},{4.7,15},{6.6,17},{8.3,17.8},{8.3,19.2},{6.4,20.1},
                    {5.5,21},{7.4,23.1},{8.2,25},{7.8,26.9},{6.9,28},{9,28.7},{9,30}});
                break;
            case "rook":
                Turn(doc,"Tapered rook tower",new double[,]{{10,0},{11,1},{11,3.4},{9,4.2},{8.3,6},
                    {7.7,7},{6.7,14},{7.3,16},{9.3,17.6},{9.3,19},{6.2,19.5},{6.2,24.5},{9,24.5},{9,26}});
                Up(doc,"Six parapet merlons",18.6,24.6,-1,s=>{
                    for(int i=0;i<6;i++){double a=i*Math.PI/3; s.Circle(7.1*Math.Cos(a),7.1*Math.Sin(a),2.25);}
                });
                break;
            case "queen":
                Turn(doc,"Queen pedestal and crown",new double[,]{{10,0},{11,1},{11,3},{9.4,4.4},{9.0,5.6},
                    {7.9,6.2},{6.5,8.2},{4.6,16.5},{4.6,18},{6.6,21},{8.8,22.4},{8.8,24},{6.4,25},
                    {5.2,26.7},{5.3,31.8},{8.4,32.5},{9,33.5},{9,35}});
                Up(doc,"Eight crown finials",24,33.8,-1,s=>{
                    for(int i=0;i<8;i++){double a=i*Math.PI/4; s.Circle(7.1*Math.Cos(a),7.1*Math.Sin(a),1.3);}
                });
                break;
            case "king":
                Turn(doc,"King pedestal and collar",new double[,]{{10,0},{11,1},{11,3},{9.8,4.2},{9.1,5.5},
                    {7.6,6.5},{6.8,8.2},{4.8,16},{5,19.5},{7,22},{9.1,23},{9.1,24.7},{7.5,25.5},{5.1,26}});
                Up(doc,"King cross shaft",25.5,36.7,-1,s=>s.Rect(-2.5,-2.8,2.5,2.8));
                Up(doc,"King cross arms",29,32,-1,s=>s.Rect(-8.5,-2.8,8.5,2.8));
                Up(doc,"King suction crown",36.3,38,-1,s=>s.Circle(0,0,9));
                break;
        }
    }
    static void Fixture(IModelDoc2 doc,string name)
    {
        if(name=="board")
        {
            Up(doc,"232 mm board substrate",0,6,Timber,s=>s.Rect(-116,-116,116,116));
            GridFaces(doc);
        }
        if(name=="rack")
        {
            Up(doc,"Capture rack deck",0,4,Ebony,s=>s.Rect(-65,-78,65,78));
            for(int r=0;r<6;r++)for(int c=0;c<5;c++)
            {
                double x=(c-2)*26,y=(r-2.5)*26;
                Up(doc,"Capture pocket "+(r*5+c+1),3.8,5,Brass,
                    s=>{s.Circle(x,y,12.8);s.Circle(x,y,12.1);});
            }
        }
        if(name=="clock")
        {
            Up(doc,"Clock body",0,21,Ebony,s=>s.Rect(-44,-24,44,24));
            Up(doc,"Recess surrounds",20.8,22,Brass,s=>{s.Circle(-22,0,11.6);s.Circle(22,0,11.6);});
            Up(doc,"Switch pistons",21.8,27.8,Ebony,s=>{s.Circle(-22,0,7.5);s.Circle(22,0,7.5);});
            Up(doc,"White player button",27.5,30,Ivory,s=>s.Circle(-22,0,10.5));
            Up(doc,"Black engine button",27.5,30,0x202426,s=>s.Circle(22,0,10.5));
            Up(doc,"Clock display bezel",20.8,22.5,0x45545A,s=>s.Rect(-34,-22,34,-13));
        }
    }
    static IFace2[] TopFaces(IModelDoc2 doc,double z)
    {
        var body=(IBody2)((object[])((IPartDoc)doc).GetBodies2(0,false))[0];
        return ((object[])body.GetFaces()).Cast<IFace2>().Where(f=>{
            if(!((ISurface)f.GetSurface()).IsPlane()) return false;
            var normal=(double[])f.Normal;
            if(normal==null || Math.Abs(normal[2])<.9999)return false;
            var p=(double[])f.GetClosestPointOn(0,0,z/1000);
            return Math.Abs(p[2]*1000-z)<.001;
        }).ToArray();
    }
    static void GridFaces(IModelDoc2 doc)
    {
        for(int axis=0;axis<2;axis++)
        {
            var oldFaces=TopFaces(doc,6);
            if(oldFaces.Length!=(axis==0?1:8))throw new Exception("Checkerboard face selection "+oldFaces.Length);
            var grid=new Sketch(doc,"Front Plane");
            for(int i=1;i<8;i++)
            {
                double p=-116+i*29;
                grid.Segment(axis==0?Xyz(p,-119,0):Xyz(-119,p,0),axis==0?Xyz(p,119,0):Xyz(119,p,0));
            }
            var sketch=grid.FinishSketch();
            doc.ClearSelection2(true);
            if(!sketch.Select2(false,4))throw new Exception("Grid projection sketch");
            var select=(ISelectData)((ISelectionMgr)doc.SelectionManager).CreateSelectData();select.Mark=1;
            foreach(var f in oldFaces)
                if(!((IEntity)f).Select4(true,(SelectData)select))throw new Exception("Grid projection face");
            doc.InsertSplitLineProject(false,false);
            doc.ClearSelection2(true);
        }
        BoardColours(doc,true);
    }
    static void BoardColours(IModelDoc2 doc,bool paint)
    {
        var faces=TopFaces(doc,6);
        if(faces.Length!=64)throw new Exception("Expected 64 separate native square faces, found "+faces.Length);
        var visited=new HashSet<int>();
        foreach(var face in faces)
        {
            double[] b=(double[])face.GetBox();
            int c=(int)Math.Round(((b[0]+b[3])*500+101.5)/29);
            int r=(int)Math.Round(((b[1]+b[4])*500+101.5)/29);
            if(c<0||c>7||r<0||r>7 || !visited.Add(c+r*8) || Math.Abs(face.GetArea()*1e6-841)>.02)
                throw new Exception("Unexpected playing square location or area");
            var expected=Colour((c+r)%2==0?Timber:Ivory);
            if(paint)face.SetMaterialPropertyValues2(expected,1,null);
            var colour=(double[])face.MaterialPropertyValues;
            if(colour==null || Enumerable.Range(0,3).Any(i=>Math.Abs(colour[i]-expected[i])>.006))
                throw new Exception("Missing native checkerboard colour at "+c+","+r);
        }
    }

    static double[] Extents(IModelDoc2 doc)
    {
        IBody2[] bodies=((object[])((IPartDoc)doc).GetBodies2(0,false)).Cast<IBody2>().ToArray();
        if(bodies.Length!=1) throw new Exception(doc.GetTitle()+" expected a single connected solid; found "+bodies.Length);
        var ext=new double[6];
        for(int i=0;i<3;i++)for(int n=0;n<2;n++)
        {
            var dir=new double[3]; dir[i]=n==0?-1:1;
            double x,y,z;
            if(!bodies[0].GetExtremePoint(dir[0],dir[1],dir[2],out x,out y,out z))
                throw new Exception("Could not read exact bounds");
            ext[n*3+i]=new[]{x,y,z}[i]*1000;
        }
        return ext;
    }
    static double[] CheckPart(IModelDoc2 doc,string name)
    {
        int index=Array.IndexOf(Parts,name);
        var e=Extents(doc);
        double w=index<6?22:name=="board"?232:name=="rack"?130:88;
        double d=index<6?22:name=="board"?232:name=="rack"?156:48;
        double[] expected={-w/2,-d/2,0,w/2,d/2,Heights[index]};
        if(Enumerable.Range(0,6).Any(i=>Math.Abs(e[i]-expected[i])>.03))
            throw new Exception(name+" bounds: "+String.Join(", ",e));
        if(name=="board") BoardColours(doc,false);
        if(name=="rack")
        {
            var top=TopFaces(doc,5);
            if(top.Length!=30) throw new Exception("Rack should have 30 separate annular faces");
            var seen=new HashSet<int>();
            foreach(var f in top)
            {
                var box=(double[])f.GetBox();
                int c=(int)Math.Round((box[0]+box[3])*500/26+2);
                int r=(int)Math.Round((box[1]+box[4])*500/26+2.5);
                if(c<0||c>4||r<0||r>5||!seen.Add(c+r*5))throw new Exception("Invalid rack XY");
                var radii=((object[])f.GetEdges()).Cast<IEdge>().Select(edge=>
                    ((double[])((ICurve)edge.GetCurve()).CircleParams)[6]*1000).OrderBy(v=>v).ToArray();
                if(radii.Length!=2 || Math.Abs(radii[0]-12.1)>.001 || Math.Abs(radii[1]-12.8)>.001)
                    throw new Exception("Incorrect rack bore or rim at "+c+","+r);
            }
        }
        if(name=="clock")
        {
            var buttons=TopFaces(doc,30).OrderBy(f=>((double[])f.GetBox())[0]).ToArray();
            if(buttons.Length!=2)throw new Exception("Expected separate switch contact faces");
            for(int i=0;i<2;i++)
            {
                var b=(double[])buttons[i].GetBox();
                if(Math.Abs((b[0]+b[3])*500-(i==0?-22:22))>.05 ||
                    Math.Abs((b[1]+b[4])*500)>.05 || Math.Abs(buttons[i].GetArea()*1e6-Math.PI*10.5*10.5)>.03)
                    throw new Exception("Incorrect switch contact surface");
            }
        }
        if(index<6)
        {
            var body=(IBody2)((object[])((IPartDoc)doc).GetBodies2(0,false))[0];
            bool cap=((object[])body.GetFaces()).Cast<IFace2>().Any(face=>{
                if(!((ISurface)face.GetSurface()).IsPlane()) return false;
                var p=(double[])face.GetClosestPointOn(0,0,Heights[index]/1000);
                return Math.Abs(p[2]*1000-Heights[index])<.001 &&
                    Math.Abs(face.GetArea()*1e6-Math.PI*81)<.03;
            });
            if(!cap)throw new Exception(name+" has no planar 18 mm suction cap");
        }
        return e;
    }
    static void WebMesh(IModelDoc2 doc,string file)
    {
        // Read the final, as-designed B-rep tessellation. STL has no unit metadata.
        // Explicitly convert native metre coordinates into mm; retain model origin.
        float[] points=(float[])((IPartDoc)doc).GetTessTriangles(true);
        if(points==null || points.Length<36 || points.Length%9!=0)throw new Exception("Empty tessellation: "+file);
        using(var writer=new BinaryWriter(File.Create(file)))
        {
            writer.Write(new byte[80]);writer.Write(points.Length/9);
            for(int i=0;i<points.Length;i+=9)
            {
                var a=new double[3];var b=new double[3];
                for(int j=0;j<3;j++){a[j]=points[i+3+j]-points[i+j];b[j]=points[i+6+j]-points[i+j];}
                double[] n={a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
                double norm=Math.Sqrt(n.Sum(v=>v*v));
                foreach(double v in n) writer.Write((float)(norm>0?v/norm:0));
                for(int j=0;j<9;j++)writer.Write(points[i+j]*1000f);
                writer.Write((ushort)0);
            }
        }
    }
    static void NativeSave(IModelDoc2 doc,string path)
    {
        int e=0,w=0;
        if(File.Exists(path)) throw new Exception("A native file already exists at "+path);
        if(!doc.Extension.SaveAs(path,0,1,null,ref e,ref w)||e!=0) throw new Exception("Save failed: "+path+" status "+e);
    }
    static IModelDoc2 Open(ISldWorks app,string path,int type)
    {
        int e=0,w=0;
        var doc=(IModelDoc2)app.OpenDoc6(path,type,1,"",ref e,ref w);
        if(doc==null || e!=0 || !String.Equals(Path.GetFullPath(doc.GetPathName()),Path.GetFullPath(path),StringComparison.OrdinalIgnoreCase))
            throw new Exception("Cannot reopen "+path+" status "+e);
        return doc;
    }
    class Site
    {
        public string Id, Part;
        public double X,Y,Z;
        public bool Dark;
        public Site(string id,string part,double x,double y,double z,bool dark=false)
        {Id=id;Part=part;X=x;Y=y;Z=z;Dark=dark;}
    }
    static List<Site> Setup()
    {
        var sites=new List<Site>{
            new Site("board","board",0,311.5,-159),new Site("rack","rack",192,275,-157),
            new Site("clock","clock",196,150,-153)};
        string[] back={"rook","knight","bishop","queen","king","bishop","knight","rook"};
        for(int rank=0;rank<8;rank++)
        {
            if(rank!=0 && rank!=1 && rank!=6 && rank!=7)continue;
            for(int file=0;file<8;file++)
            {
                string square=Char.ConvertFromUtf32('a'+file)+(rank+1);
                sites.Add(new Site(square,rank==0||rank==7?back[file]:"pawn",
                    (file-3.5)*29,210+rank*29,-153,rank>=6));
            }
        }
        return sites;
    }
    static void VerifyComponents(IAssemblyDoc asm,List<Site> sites,string dir)
    {
        IComponent2[] parts=((object[])asm.GetComponents(true)).Cast<IComponent2>().ToArray();
        if(parts.Length!=sites.Count) throw new Exception("Component count "+parts.Length);
        foreach(Site site in sites)
        {
            IComponent2 c=parts.Single(p=>p.ComponentReference==site.Id);
            string partPath=Path.Combine(dir,site.Part+".SLDPRT");
            if(!String.Equals(c.GetPathName(),partPath,StringComparison.OrdinalIgnoreCase) || !c.IsFixed() ||
                c.IsSuppressed() || c.GetModelDoc2()==null) throw new Exception("Unresolved or misplaced reference "+site.Id);
            double[] a=(double[])((IMathTransform)c.Transform2).ArrayData;
            if(Enumerable.Range(0,3).Any(i=>Math.Abs(a[9+i]*1000-new[]{site.X,site.Y,site.Z}[i])>.01))
                throw new Exception("Placement failed for "+site.Id);
        }
    }
    static void MakeAssembly(ISldWorks app,string dir,string assembly,List<Site> sites)
    {
        int e=0;
        var doc=(IModelDoc2)app.NewDocument(Path.Combine(Templates,"Assembly.ASMDOT"),0,0,0);
        if(doc==null) throw new Exception("Missing assembly template.");
        try
        {
            var asm=(IAssemblyDoc)doc;var math=(IMathUtility)app.GetMathUtility();
            foreach(var site in sites)
            {
                string path=Path.Combine(dir,site.Part+".SLDPRT");
                Open(app,path,1);
                if(app.ActivateDoc3(doc.GetTitle(),false,0,ref e)==null)throw new Exception("Assembly activation failed");
                var c=(IComponent2)asm.AddComponent5(path,0,"",false,"",0,0,0);
                if(c==null)throw new Exception("Insert failed "+site.Id);
                doc.ClearSelection2(true);
                if(c.IsFixed()){c.Select4(false,null,false);asm.UnfixComponent();doc.ClearSelection2(true);}
                double s=site.Dark && site.Part=="knight"?-1:1;
                double[] placement={s,0,0,0,s,0,0,0,1,site.X/1000,site.Y/1000,site.Z/1000,1,0,0,0};
                c.Transform2=(MathTransform)math.CreateTransform(placement);
                c.ComponentReference=site.Id;
                if(site.Id.Length==2)c.SetMaterialPropertyValues2(Colour(site.Dark?Ebony:Ivory),1,null);
                if(!c.Select4(false,null,false)) throw new Exception("Cannot select "+site.Id);
                asm.FixComponent();doc.ClearSelection2(true);
            }
            doc.ForceRebuild3(false);VerifyComponents(asm,sites,dir);
            doc.ShowNamedView2("*Isometric",7);doc.ViewZoomtofit2();
            NativeSave(doc,assembly);
        }
        finally{app.CloseDoc(doc.GetTitle());}
    }
    public static object Run(ISldWorks app,IModelDoc2 unused,string repo)
    {
        if(repo.StartsWith("check|",StringComparison.Ordinal))
            return ReadBack(app,Path.GetFullPath(repo.Substring(6)));
        repo=Path.GetFullPath(repo);
        string dir=Path.Combine(repo,"cad","parts");
        string web=Path.Combine(repo,"public","chess-cad");
        string assembly=Path.Combine(repo,"cad","Chess-Cell.SLDASM");
        Directory.CreateDirectory(dir);Directory.CreateDirectory(web);
        var initial=(app.GetDocuments() as object[] ?? new object[0]).Cast<IModelDoc2>().ToArray();
        var old=initial.Select(d=>d.GetPathName()).ToArray();
        if(initial.Any(d=>!String.IsNullOrEmpty(d.GetPathName())&&
            Path.GetFullPath(d.GetPathName()).StartsWith(Path.Combine(repo,"cad")+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)))
            throw new Exception("Close project CAD files before regenerating; open documents may have unsaved edits.");
        bool progress=app.CommandInProgress;
        var bounds=new Dictionary<string,double[]>();
        try
        {
            app.CommandInProgress=true;
            foreach(string part in Parts)
            {
                string path=Path.Combine(dir,part+".SLDPRT");
                IModelDoc2 doc=null;
                try
                {
                    if(File.Exists(path))doc=Open(app,path,1);
                    else
                    {
                        doc=(IModelDoc2)app.NewDocument(Path.Combine(Templates,"Part.PRTDOT"),0,0,0);
                        if(doc==null)throw new Exception("Missing part template.");
                        if(Array.IndexOf(Parts,part)<6){Piece(doc,part,Heights[Array.IndexOf(Parts,part)]);doc.MaterialPropertyValues=Colour(Ivory);}
                        else Fixture(doc,part);
                        doc.ForceRebuild3(false);CheckPart(doc,part);
                        doc.ShowNamedView2("*Isometric",7);doc.ViewZoomtofit2();NativeSave(doc,path);
                    }
                    bounds[part]=CheckPart(doc,part); WebMesh(doc,Path.Combine(web,part+".stl"));
                }
                finally{if(doc!=null)app.CloseDoc(doc.GetTitle());}
            }
            var sites=Setup();
            if(!File.Exists(assembly))MakeAssembly(app,dir,assembly,sites);
            foreach(string p in Parts)
            {
                var doc=(IModelDoc2)app.GetOpenDocumentByName(Path.Combine(dir,p+".SLDPRT"));
                if(doc!=null)app.CloseDoc(doc.GetTitle());
            }
            var reopened=Open(app,assembly,2);
            try{((IAssemblyDoc)reopened).ResolveAllLightWeightComponents(false);VerifyComponents((IAssemblyDoc)reopened,sites,dir);}
            finally{app.CloseDoc(reopened.GetTitle());}
            return new {assembly,components=sites.Count,flatCapDiameterMm=18,occupiedSquares=32,capturePlaces=30,bounds};
        }
        finally
        {
            app.CommandInProgress=progress;
            foreach(string p in Parts)
            {
                var doc=(IModelDoc2)app.GetOpenDocumentByName(Path.Combine(dir,p+".SLDPRT"));
                if(doc!=null && !old.Contains(doc.GetPathName(),StringComparer.OrdinalIgnoreCase))app.CloseDoc(doc.GetTitle());
            }
        }
    }

    public static object RunLocal(string repo)
    {
        var app=(ISldWorks)System.Runtime.InteropServices.Marshal.GetActiveObject("SldWorks.Application");
        return Run(app,null,repo);
    }

    static object ReadBack(ISldWorks app,string repo)
    {
        string root=Path.Combine(repo,"cad"),dir=Path.Combine(root,"parts");
        string assembly=Path.Combine(root,"Chess-Cell.SLDASM");
        // An already open same-named component can supersede the file in this checkout.
        var open=(app.GetDocuments() as object[] ?? new object[0]).Cast<IModelDoc2>().ToArray();
        if(open.Any(d=>!String.IsNullOrEmpty(d.GetPathName()) &&
            (Parts.Contains(Path.GetFileNameWithoutExtension(d.GetPathName()),StringComparer.OrdinalIgnoreCase) ||
            String.Equals(Path.GetFileName(d.GetPathName()),"Chess-Cell.SLDASM",StringComparison.OrdinalIgnoreCase))))
            throw new Exception("Close open copies of the chess models before checking this checkout.");
        int e=0,w=0;
        var reopened=(IModelDoc2)app.OpenDoc6(assembly,2,3,"",ref e,ref w);
        if(reopened==null||e!=0)throw new Exception("Unable to open "+assembly+" error "+e);
        try
        {
            var asm=(IAssemblyDoc)reopened;
            asm.ResolveAllLightWeightComponents(false);VerifyComponents(asm,Setup(),dir);
            var groups=((object[])asm.GetComponents(true)).Cast<IComponent2>()
                .GroupBy(c=>Path.GetFileNameWithoutExtension(c.GetPathName())).ToArray();
            foreach(var group in groups)CheckPart((IModelDoc2)group.First().GetModelDoc2(),group.Key);
            return new {parts=groups.Length,assemblyOccurrences=35,occupiedSquares=32,
                checkeredFaces=64,captureBores=30,captureDiameterMm=24.2,placements="User 0",localReferences=true};
        }
        finally{app.CloseDoc(reopened.GetTitle());}
    }
}
