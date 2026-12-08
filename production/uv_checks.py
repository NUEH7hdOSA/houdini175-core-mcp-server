"""Pure numeric checks for the emitted UV subset; no file or Houdini imports."""
import math
from collections import defaultdict
from obj_shape import TOLERANCE, directed_ring


class UVComparisonError(ValueError):
    """A specific difference that was measured on corresponding corners."""
    def __init__(self, checkpoint, message):
        super(UVComparisonError, self).__init__(message)
        self.checkpoint = checkpoint


def statistics(polygons):
 values=[uv for polygon in polygons for uv in polygon]
 if not values or any(len(uv)<2 or any(math.isnan(c) or math.isinf(c) or abs(c)>1000000 for c in uv) for uv in values):raise ValueError('Finite bounded UV values required')
 areas=[]
 for polygon in polygons:
  area=.5*sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(polygon,polygon[1:]+polygon[:1]));areas.append(area)
 return {'corner_count':len(values),'range':[[min(uv[i] for uv in values),max(uv[i] for uv in values)] for i in (0,1)],'signed_area_range':[min(areas),max(areas)],'degenerate_primitives':sum(abs(a)<1e-10 for a in areas)}
def validate_snapshot(value):
 if not isinstance(value,(list,tuple)) or not value:raise ValueError('Corner snapshot required')
 for polygon in value:
  if not isinstance(polygon,(list,tuple)) or not polygon:raise ValueError('Polygon corners required')
  for corner in polygon:
   if not isinstance(corner,(list,tuple)) or len(corner)!=2:raise ValueError('Position and UV required')
   for vector,lengths in ((corner[0],(3,)),(corner[1],(2,3))):
    if not isinstance(vector,(list,tuple)) or len(vector) not in lengths or any(type(c) not in (int,float) or math.isnan(c) or math.isinf(c) or abs(c)>1000000 for c in vector):raise ValueError('Finite correctly dimensioned coordinates required')
def compare_corners(left,right):
 validate_snapshot(left);validate_snapshot(right)
 if len(left)!=len(right):raise ValueError('Primitive count changed')
 position=0.;uv=0.
 for a,b in zip(left,right):
  if len(a)!=len(b):raise ValueError('Corner count changed')
  for x,y in zip(a,b):
   position=max(position,max(abs(c-d) for c,d in zip(x[0],y[0])))
   uv=max(uv,max(abs(c-d) for c,d in zip(x[1][:2],y[1][:2])))
 if position>TOLERANCE:raise ValueError('Position export tolerance exceeded')
 if uv>TOLERANCE:raise UVComparisonError('returned_uv_changed', 'U/V export tolerance exceeded')
 return {'max_position_error':position,'max_uv_error':uv}


def uv_key(corners):
    return tuple((uv[0], uv[1], uv[2] if len(uv) == 3 else 0.) for _, uv in corners)


def group_corners(snapshot, faces, point_map=None):
    validate_snapshot(snapshot)
    if len(snapshot) != len(faces):
        raise ValueError('UV face count disagrees with geometry')
    groups = defaultdict(list)
    for corners, face in zip(snapshot, faces):
        if len(corners) != len(face):
            raise ValueError('UV corner count disagrees with geometry')
        ring = tuple(face) if point_map is None else tuple(point_map[p] for p in face)
        key = directed_ring(ring)
        # Keep the directed order. Only repeated point IDs can tie for the start.
        offsets = [i for i, p in enumerate(ring) if p == key[0] and ring[i:] + ring[:i] == key]
        rotations = (corners[i:] + corners[:i] for i in offsets)
        groups[key].append(min(rotations, key=uv_key))
    return groups


def measure_group(left, right):
    measured = compare_corners(left, right)
    w_error = 0.
    explicit = 0
    for a, b in zip(left, right):
        for (_, src), (_, dst) in zip(a, b):
            if len(src) == len(dst) == 3:
                explicit += 1
            if len(src) == 3 and src[2] != 0 and len(dst) != 3:
                raise UVComparisonError('returned_w_missing', 'Nonzero OBJ texture W missing')
            w_error = max(w_error, abs((src[2] if len(src) == 3 else 0.)
                                       - (dst[2] if len(dst) == 3 else 0.)))
    if w_error > TOLERANCE:
        raise UVComparisonError('returned_w_changed', 'OBJ texture W changed')
    return measured['max_position_error'], measured['max_uv_error'], w_error, explicit


def compare_mapped_corners(left, right, source_faces, returned_faces, point_map):
    source = group_corners(left, source_faces)
    returned = group_corners(right, returned_faces, point_map)
    if set(source) != set(returned):
        raise ValueError('UV faces lack matching directed point rings')
    pos = uv = w = 0.
    explicit = 0
    for key, src in source.items():
        dst = returned[key]
        if len(src) != len(dst):
            raise ValueError('UV face multiplicity changed')
        try:
            errors = measure_group(src, dst)
        except ValueError:
            if len(src) == 1:
                raise
            # Identical directed faces have no unique face ID after reordering.
            # Accept a verified one-to-one pairing; never pool independent corners.
            try:
                errors = measure_group(sorted(src, key=uv_key), sorted(dst, key=uv_key))
            except ValueError:
                raise ValueError('UV correspondence on repeated directed faces was not verified')
        pos, uv, w = max(pos, errors[0]), max(uv, errors[1]), max(w, errors[2])
        explicit += errors[3]
    return {'max_position_error': pos, 'max_uv_error': uv, 'max_w_error': w,
            'explicit_w_pairs': explicit, 'corners': sum(map(len, source_faces)),
            'matched_by': 'directed_point_rings'}
