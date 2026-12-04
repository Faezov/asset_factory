"""Section-based fitting for upright shirts with two extended sleeves."""
import numpy as np

from equipment_builder.legs import sections, mesh_edges
from equipment_builder.common import opt, triangles, tree, skin_weights


def orient(points, faces, yaw):
    # Pixal3D imports Z-up in Blender. Find the sleeve span in the horizontal plane.
    p = points - (points.min(0) + points.max(0)) * .5
    _, vectors = np.linalg.eigh(np.cov(p[:, :2].T))
    x = vectors[:, -1]
    if x[0] < 0:
        x = -x
    angle = np.deg2rad(yaw) - np.arctan2(x[1], x[0])
    c, s = np.cos(angle), np.sin(angle)
    p[:, :2] = p[:, :2] @ np.array([[c, s], [-s, c]])
    h = np.ptp(p[:, 2])
    p /= h
    p[:, 2] -= p[:, 2].min()
    return p, dict(original_height=float(h), sleeve_axis_xy=x.tolist(), front_yaw_degrees=yaw)


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def profiles(rings):
    rows = []
    for ring in rings:
        if len(ring) < 4:
            raise ValueError('Could not find a continuous shirt or character section')
        low, high = np.quantile(ring, [.012, .988], axis=0)
        rows.append(np.r_[(low + high) / 2, (high - low) / 2])
    values = np.array(rows)
    for _ in range(2):
        pad = np.pad(values, ((1, 1), (0, 0)), mode='edge')
        values = (pad[:-2] + 2 * values + pad[2:]) / 4
    return values


def sample(levels, values, z):
    return np.column_stack([np.interp(z, levels, col) for col in values.T])


def sleeve_rings(p, edges, x):
    return sections(p[:, [1, 2, 0]], edges, x)


class Torso:
    def __init__(self, body, rig, raw, faces, clearance, tailored=True):
        self.clearance = clearance
        self.names = {b.name.split(':')[-1]: b.name for b in rig.data.bones}
        j = {b.name.split(':')[-1]: np.array(rig.matrix_world @ b.head_local) for b in rig.data.bones}
        self.center = (j['LeftArm'] + j['RightArm']) / 2
        x = j['LeftArm'] - j['RightArm']
        x[2] = 0
        x /= np.linalg.norm(x)
        self.axes = np.array([x, [-x[1], x[0], 0], [0, 0, 1]])
        self.joints = j = {k: self.local(p) for k, p in j.items()}
        self.height = j['Neck'][2] - j['Hips'][2]
        bp = self.local(opt.world_vertices(body))
        be, se = mesh_edges(triangles(body)), mesh_edges(faces)
        # The first lateral section that loses the lower trunk marks the sleeve root.
        self.sleeves = []
        scale = []
        for sign, side in [(-1, 'Right'), (1, 'Left')]:
            end = np.max(sign * raw[:, 0])
            grid = np.linspace(.06, .95, 90) * end
            rings = sleeve_rings(raw, se, sign * grid)
            bottoms = np.array([np.quantile(r[:, 1], .04) for r in rings])
            i = np.flatnonzero(bottoms > np.quantile(bottoms[-18:], .5) - .17)
            if not len(i) or i[0] == 0:
                raise ValueError('Expected a shirt with a hanging torso and two extended sleeves')
            root = grid[i[0]]
            u = np.linspace(0, 1, 39)
            src = profiles(sleeve_rings(raw, se, sign * (root + u * (end * .972 - root))))
            sj, ej, wj = [j[side + bone] for bone in ('Arm', 'ForeArm', 'Hand')]
            scale.append(abs(sj[0]) / root)
            coverage = (end - root) * scale[-1] / abs(wj[0] - sj[0])
            reach = min(.99, coverage + .17 * smooth((coverage - .58) / .26))
            cuff = sj[0] + reach * (wj[0] - sj[0])
            levels = sj[0] + u * (cuff - sj[0]) * .972
            line = np.array([sj, ej, wj])
            centers = np.column_stack([np.interp(sign * levels, sign * line[:, 0], v) for v in line[:, 1:].T])
            rings = sleeve_rings(bp, be, levels)
            # Exclude the latissimus/torso in the first transverse shoulder planes.
            rings = [r[r[:, 1] > c[1] - .20 * self.height] for r, c in zip(rings, centers)]
            dst = profiles(rings)
            dst[:, 2:] = np.maximum(dst[:, 2:] + 2.1 * clearance, src[:, 2:] * scale[-1])
            self.sleeves.append((sign, root, end, u, src, dst, sj[0], cuff))
        self.scale = float(np.mean(scale))
        self.root = float(np.mean([arm[1] for arm in self.sleeves]))
        source_shoulder = float(np.mean([arm[4][0, 1] for arm in self.sleeves]))
        hem = np.clip(-source_shoulder * self.scale, j['Hips'][2] - .20*self.height, j['Hips'][2])
        collar = j['Neck'][2] + .65 * (j['Head'][2] - j['Neck'][2])
        self.sz = [0, source_shoulder, 1]
        self.dz = [hem, 0, collar]
        self.z = np.linspace(.06, .91, 43)
        dstz = np.interp(self.z, self.sz, self.dz)
        src_rings = sections(raw, se, self.z)
        dst_rings = sections(bp, be, dstz)
        # Shoulder slices include both arms. Limit the trunk profile before they spread.
        self.src = profiles([r[np.abs(r[:, 0]) <= 1.06*self.root] for r in src_rings])
        self.dst = profiles([r[np.abs(r[:, 0]) <= 1.06*abs(j['LeftArm'][0])] for r in dst_rings])
        self.dst[:, 2:] = np.maximum(self.dst[:, 2:] + clearance * 2.3, self.src[:, 2:] * self.scale * 1.065)
        self.dst[:, 2:] = np.minimum(self.dst[:, 2:], self.src[:, 2:] * self.scale * 1.6)
        # Estimate the neck opening at the base of the head, above the shoulder mass.
        neck_ring, = sections(bp, be, [j['Neck'][2] + .86*(j['Head'][2]-j['Neck'][2])])
        self.neck = profiles([neck_ring])[0]
        self.meta = dict(source_shoulder_z=source_shoulder, hem_world_z=float(hem+self.center[2]),
                         source_sleeve_roots=[a[1] for a in self.sleeves],
                         cuff_world=[self.world(np.r_[a[-1], a[5][-1,:2]]).tolist() for a in self.sleeves],
                         neck_section=self.neck.tolist(),
                         reference_skeleton={k:self.world(j[k]).tolist() for k in
                            ('Neck','Hips','LeftArm','RightArm','LeftForeArm','RightForeArm','LeftHand','RightHand')})

    def local(self, points):
        return (points - self.center) @ self.axes.T

    def world(self, points):
        return points @ self.axes + self.center

    def sleeve(self, p, arm):
        sign, root, end, u, src, dst, start, cuff = arm
        t = (sign*p[:, 0] - root) / (end-root)
        a = sample(.972*u, src, t)
        b = sample(.972*u, dst, t)
        yz = b[:, :2] + (p[:, 1:] - a[:, :2]) * b[:, 2:] / a[:, 2:]
        mapped = np.column_stack([start+t*(cuff-start), yz])
        mix = smooth((sign*p[:, 0]/root - .74)/.40) * smooth((p[:, 2]-a[:, 1]+.26)/.14)
        return mapped, mix, a, t

    def map(self, p):
        src, dst = sample(self.z,self.src,p[:,2]), sample(self.z,self.dst,p[:,2])
        q = np.column_stack([dst[:,:2] + (p[:,:2]-src[:,:2])*dst[:,2:]/src[:,2:],
                             np.interp(p[:,2],self.sz,self.dz)])
        for arm in self.sleeves:
            mapped, w, _, _ = self.sleeve(p, arm)
            q += w[:,None]*(mapped-q)
        return self.world(q)

    def wearing_ease(self, raw, mapped, faces, body):
        """Lift connected fabric patches over biceps and chest, retaining crease relief."""
        q = self.local(mapped)
        bvh = tree(self.local(opt.world_vertices(body)), triangles(body))
        trunk = sample(self.z, self.dst, raw[:, 2])
        centers = np.column_stack([trunk[:, :2], q[:, 2]])
        for arm in self.sleeves:
            m, w, _, t = self.sleeve(raw, arm)
            profile = sample(.972*arm[3], arm[5], t)
            arm_center = np.column_stack([m[:, 0], profile[:, :2]])
            centers += w[:, None]*(arm_center-centers)
        radial = q-centers
        radius = np.linalg.norm(radial, axis=1)
        radial /= np.maximum(radius[:, None], 1e-8)
        margin = np.full(len(q), 1.6*self.clearance)
        # Air across the front panel spans the pectoral detail underneath.
        chest = np.exp(-((q[:, 2]+.21*self.height)/(.25*self.height))**2)
        chest *= 1-smooth((abs(q[:, 0])-.52*abs(self.joints['LeftArm'][0]))/(.28*self.height))
        margin += .035*self.height*chest*smooth((-radial[:, 1]-.30)/.55)
        deficit = np.zeros(len(q))
        for i in np.flatnonzero(radius>.01*self.height):
            hit = bvh.ray_cast(centers[i], radial[i], radius[i]+.19*self.height)[0]
            if hit is not None:
                deficit[i] = max(0, (np.asarray(hit)-centers[i])@radial[i] + margin[i]-radius[i])
        # Spread a local deficit across adjacent folds so a nipple or muscle bump
        # does not emboss its own outline in the visible shirt.
        edges=mesh_edges(faces)
        deficit=np.minimum(deficit,.082*self.height)
        for _ in range(5):
            prev=deficit.copy()
            for a,b in (edges.T,edges.T[::-1]):
                np.maximum.at(deficit,a,prev[b]*.86)
        return self.world(q+radial*deficit[:,None])

    def hem_weights(self, points, weights, names, trousers):
        top=self.local(opt.world_vertices(trousers))[:,2].max()
        z=self.local(points)[:,2]
        factor=smooth((top+.065*self.height-z)/(.10*self.height))
        mask=factor>0
        if mask.any():
            bands=skin_weights(trousers,points[mask],names,lambda w:w)
            weights[mask]+=(bands-weights[mask])*factor[mask,None]
        return weights

    def smooth_shoulders(self, points, weights, faces):
        edges=mesh_edges(faces)
        a,b=np.concatenate([edges,edges[:,::-1]]).T
        degree=np.maximum(np.bincount(a,minlength=len(points)),1)[:,None]
        pos=self.local(points)
        shoulder=np.minimum.reduce([np.linalg.norm(pos-self.joints[s+'Arm'],axis=1) for s in ('Left','Right')])
        alpha=(.57*(1-smooth((shoulder-.16*self.height)/(.29*self.height))))[:,None]
        for _ in range(6):
            sums=np.zeros_like(weights)
            np.add.at(sums,a,weights[b])
            weights=weights*(1-alpha)+alpha*sums/degree
        discard=np.argsort(weights,axis=1)[:,:-4]
        np.put_along_axis(weights,discard,0.,axis=1)
        return weights/weights.sum(1)[:,None]

    def opening_field(self, p, faces):
        """Remove recessed plugs reachable through each opening and shield the outer cloth."""
        from mathutils import Vector
        q = self.local(self.map(p))
        trunk = sample(self.z, self.src, p[:,2])
        torso_radial = p[:,:2] - trunk[:,:2]
        r = np.linalg.norm(torso_radial / trunk[:,2:], axis=1)
        neck_radial = (q[:,:2]-self.neck[:2]) / (self.neck[2:]+self.clearance)
        ends = [(np.maximum(r-.97,(p[:,2]-.31)*3),torso_radial,2,-1),
                (np.maximum(np.linalg.norm(neck_radial,axis=1)-1.08,(.60-p[:,2])*3),
                 neck_radial,2,1)]
        for arm in self.sleeves:
            _, _, a, t = self.sleeve(p,arm)
            radial = p[:,1:]-a[:,:2]
            r = np.linalg.norm(radial/a[:,2:],axis=1)
            ends.append((np.maximum(r-.97,(.62-t)*3),radial,0,arm[0]))
        bvh=tree(p,faces)
        edges=mesh_edges(faces)
        neighbors=[[] for _ in p]
        for a,b in edges:
            neighbors[a].append(b);neighbors[b].append(a)

        def components(mask):
            pending=set(np.flatnonzero(mask))
            while pending:
                stack=[pending.pop()]; component=[]
                while stack:
                    i=stack.pop();component.append(i)
                    for n in neighbors[i]:
                        if n in pending: pending.remove(n);stack.append(n)
                yield component

        original=self.apertures(self.map(p),faces,depth_scale=2)
        labels=['hem','neck','right_cuff','left_cuff']
        result=np.ones(len(p))
        for label,(signed,radial,axis,side) in zip(labels,ends):
            if original[label]['clear_probes']==original[label]['probes']:
                continue
            cross=[i for i in range(3) if i!=axis]
            axial=np.eye(3)[axis]*side
            interior=np.zeros(len(p),bool)
            # A radial ray hitting the point first sees the exterior, even in a deep fold.
            # Additional azimuths protect undercuts and the original collar/lace.
            for i in np.flatnonzero(signed<.03):
                heading=radial[i]/max(np.linalg.norm(radial[i]),1e-8)
                transverse=np.array([-heading[1],heading[0]])
                depth=2.
                for angle in [0,-.52,.52,-1.05,1.05]:
                    ray=np.zeros(3)
                    ray[cross]=np.cos(angle)*heading+np.sin(angle)*transverse
                    hit=bvh.ray_cast(Vector(p[i]+2*ray),Vector(-ray),2.004)[0]
                    if hit is not None:
                        depth=min(depth,np.linalg.norm(np.asarray(hit)-p[i]))
                    if depth<.004: break
                signed[i]=max(signed[i],.010-depth)
                if signed[i]<0 and bvh.ray_cast(p[i]+axial*.0003,axial)[0] is None:
                    interior[i]=True
            # Keep one cut per actual cap. Disjoint pockets in the fabric are unrelated.
            groups=list(components(signed<0))
            if not groups: continue
            patch=max(groups,key=lambda g:np.count_nonzero(interior[g]))
            if not np.any(interior[patch]): continue
            affected=np.zeros(len(p),bool);affected[patch]=True
            for piece in components(~affected):
                if len(piece)<len(patch) and any(affected[n] for i in piece for n in neighbors[i]):
                    affected[piece]=True
            values=np.maximum(abs(signed),.0001)
            values[affected]*=-1
            result=np.minimum(result,values)
        return result

    def skin_rule(self,q):
        bones = ['Hips','Spine','Spine1','Spine2','Neck','LeftUpLeg','RightUpLeg']
        bones += [side+b for side in ('Left','Right') for b in ('Shoulder','Arm','ForeArm','Hand')]
        return [self.names[b] for b in bones], lambda w:w

    def soften_skin(self, q, raw, names, weights):
        p = self.local(q)
        for arm, side in zip(self.sleeves, ('Right','Left')):
            sign = arm[0]
            shoulder,elbow,wrist = [self.joints[side+b][0]*sign for b in ('Arm','ForeArm','Hand')]
            x = sign*p[:,0]
            width = .35*(elbow-shoulder)
            forearm = smooth((x-elbow+width)/(2*width))
            hand = .42*smooth((x-wrist+.16*(wrist-elbow))/(.22*(wrist-elbow)))
            band = np.zeros_like(weights)
            for b,w in [('Arm',1-forearm),('ForeArm',forearm*(1-hand)),('Hand',forearm*hand)]:
                band[:,names.index(self.names[side+b])] = w
            mix = (.75*smooth((x-shoulder)/(.43*(elbow-shoulder))))[:,None]
            weights = (1-mix)*weights + mix*band
        drop = np.argsort(weights,axis=1)[:,:-4]
        np.put_along_axis(weights,drop,0.,axis=1)
        return weights/weights.sum(1)[:,None]

    def over_trousers(self, points, layer):
        """Envelope of the underlying waistband, queried radially at actual hem heights."""
        p=self.local(points)
        lp=self.local(opt.world_vertices(layer))
        bvh=tree(lp,triangles(layer))
        top=lp[:,2].max()
        for i in np.flatnonzero(p[:,2]<top+.065*self.height):
            dz=max(0,p[i,2]-top)
            z=min(p[i,2],top-.022*self.height)
            center=self.joints['Hips'][:2]
            ray=p[i,:2]-center
            radius=np.linalg.norm(ray)
            if radius<.02*self.height: continue
            ray/=radius
            origin=np.r_[center+ray*self.height*2,z]
            hit=bvh.ray_cast(origin,np.r_[-ray,0])[0]
            if hit is not None:
                required=(np.array(hit)[:2]-center)@ray+1.4*self.clearance
                p[i,:2]+=ray*max(0,required-radius)*(1-smooth(dz/(.065*self.height)))
        return self.world(p)

    def apertures(self, p, faces, depth_scale=1):
        """Test a short axial passage through the fitted shirt at each end."""
        q=self.local(p)
        bvh=tree(q,faces)
        zlow=self.dz[0]
        trunk=self.dst[0]
        ends=[('hem',np.r_[trunk[:2],zlow-.02],np.array([0,0,1.]),[0,1],trunk[2:],.26*self.height),
              ('neck',np.r_[self.neck[:2],self.dz[-1]+.025],np.array([0,0,-1.]),[0,1],self.neck[2:],.26*self.height)]
        for arm,side in zip(self.sleeves,('right','left')):
            sign,_,_,_,_,dst,_,cuff=arm
            ends.append((side+'_cuff',np.r_[cuff+sign*.025,dst[-1,:2]],np.array([-sign,0,0.]),
                         [1,2],dst[-1,2:],.23*self.height))
        report={}
        for name, origin, direction, axes, radius, depth in ends:
            passed=0
            for offset in [(0,0),(.28,0),(-.28,0),(0,.28),(0,-.28)]:
                start=origin.copy()
                start[axes]+=radius*offset
                passed+=bvh.ray_cast(start,direction,depth*depth_scale)[0] is None
            report[name]=dict(clear_probes=passed,probes=5)
        return report


def open_plugs(mesh, raw, field):
    """Clip triangles on a scalar isocontour, interpolating each original UV corner."""
    import bpy
    old=mesh.data
    old.calc_loop_triangles()
    uv=np.array([v.uv[:] for v in old.uv_layers.active.data])
    points=[]; faces=[]; corners=[]; ids={}
    def emit(key,p):
        if key not in ids:
            ids[key]=len(points);points.append(p)
        return ids[key]
    for tri in old.loop_triangles:
        verts=list(tri.vertices); chart=uv[list(tri.loops)]
        poly=[]
        for k,i in enumerate(verts):
            before=(k-1)%3;j=verts[before]
            if (field[i]>=0)!=(field[j]>=0):
                t=field[j]/(field[j]-field[i])
                key=(min(i,j),max(i,j))
                index=emit(key,raw[j]+t*(raw[i]-raw[j]))
                poly.append((index,chart[before]+t*(chart[k]-chart[before])))
            if field[i]>=0:
                poly.append((emit(i,raw[i]),chart[k]))
        for k in range(1,len(poly)-1):
            f=(poly[0],poly[k],poly[k+1])
            if len({i for i,_ in f})==3:
                faces.append([i for i,_ in f]);corners.extend(uv for _,uv in f)
    data=bpy.data.meshes.new('Open shirt surface')
    data.from_pydata(points,[],faces);data.update()
    data.materials.append(old.materials[0])
    layer=data.uv_layers.new(name=old.uv_layers.active.name)
    layer.data.foreach_set('uv',np.asarray(corners,np.float32).ravel())
    data.polygons.foreach_set('use_smooth',np.ones(len(faces),dtype=bool))
    mesh.data=data
    bpy.data.meshes.remove(old)
    return np.array(points)
