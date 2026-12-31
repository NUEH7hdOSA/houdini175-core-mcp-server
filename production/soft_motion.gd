# Soft places of a character that swing with every motion (Godot 4). Written by soft_motion; the numbers are in the springs file next to it.
#
# Put this on any node, set springs to the .json file and character to the scene of the .glb. It moves only the morphs called soft_...
# amount, firmness, settling and tension can be changed while the game runs. Call calm() after a teleport or a cut.
extends Node

@export_file("*.json") var springs: String
@export var character: Node
## 0 none, 1 as made, 2 twice as much
@export_range(0.0, 3.0) var amount := 1.0
## below 1 softer, above 1 firmer
@export_range(0.3, 3.0) var firmness := 1.0
## above 1 swings on for longer
@export_range(0.3, 5.0) var settling := 1.0
## of the muscles under the fat (places made with muscle): 0 slack, 1 tensed, below 0 as made
@export_range(-1.0, 1.0) var tension := -1.0

const GRAVITY := 9.81
const JUMP := 1.0          # metres in one frame: a teleport, no blow

var _skeleton: Skeleton3D
var _places: Array[Dictionary] = []


func _ready() -> void:
	process_priority = 100          # after the animation of this frame
	if springs != "":
		setup(springs, character if character else get_parent())


func setup(file: String, root: Node) -> void:
	_places.clear()
	var data = JSON.parse_string(FileAccess.get_file_as_string(file))
	if not data is Dictionary or data.get("format") != "soft-motion/1":
		push_error("soft_motion: %s is no springs file" % file)
		return
	_skeleton = _first(root, "Skeleton3D") as Skeleton3D
	if _skeleton == null:
		push_error("soft_motion: no Skeleton3D below %s" % root)
		return
	var meshes: Array[Node] = root.find_children("*", "MeshInstance3D", true, false)
	for p in data["places"]:
		var bone := _skeleton.find_bone(p["joint"])
		if bone < 0:          # Godot replaces : and / in names
			bone = _skeleton.find_bone(String(p["joint"]).replace(":", "_").replace("/", "_"))
		if bone < 0:
			push_warning("soft_motion: no bone %s" % p["joint"])
			continue
		var targets := []
		for mesh: MeshInstance3D in meshes:
			var at := mesh.find_blend_shape_by_name(p["morphs"][0]) if mesh.mesh else -1
			if at >= 0:
				targets.append([mesh, at])
		var push := []
		for q in p["push"]:
			push.append(Vector3(q[0], q[1], q[2]))
		var a = p["anchor"]
		var d = p["down"]
		var x := PackedFloat64Array()
		x.resize(push.size())
		_places.append({"bone": bone, "targets": targets, "push": push, "anchor": Vector3(a[0], a[1], a[2]), "down": Vector3(d[0], d[1], d[2]), "omega": p["omega"], "decay": p["decay"],
			"size": p["size"], "limit": p["limit"], "amount": p["amount"], "tension": p["tension"], "muscle": p["muscle"], "tighten": p["tighten"], "x": x, "v": x.duplicate(), "steps": 0, "last": Vector3.ZERO, "speed": Vector3.ZERO})


func calm() -> void:
	for p in _places:
		p["x"].fill(0.0)
		p["v"].fill(0.0)
		p["steps"] = 0


## A blow from outside, in metres per second: a hit, a landing of your own.
func poke(blow: Vector3) -> void:
	for p in _places:
		var turn := (_skeleton.global_transform * _skeleton.get_bone_global_pose(p["bone"])).basis.orthonormalized()
		var own := blow * turn
		for i in p["push"].size():
			p["v"][i] += p["push"][i].dot(own)


func _process(delta: float) -> void:
	if delta > 0.0 and _skeleton:
		step(minf(delta, 0.1))


func step(dt: float) -> void:
	for p in _places:
		var pose := _skeleton.global_transform * _skeleton.get_bone_global_pose(p["bone"])
		var turn := pose.basis.orthonormalized()
		var at: Vector3 = pose * (p["anchor"] as Vector3)
		var speed: Vector3 = (at - p["last"]) / dt
		var blow := (Vector3(0, -GRAVITY, 0) * turn - GRAVITY * (p["down"] as Vector3)) * dt
		if p["steps"] > 0 and at.distance_to(p["last"]) > JUMP:
			p["steps"] = 0
		if p["steps"] > 1:
			blow -= (speed - p["speed"]) * turn
		p["steps"] += 1
		p["last"] = at
		p["speed"] = speed
		var x: PackedFloat64Array = p["x"]
		var v: PackedFloat64Array = p["v"]
		var omega := PackedFloat64Array()
		var made := float(p["tension"])
		var tense := tension if tension >= 0.0 else made
		for i in x.size():
			var part := float(p["muscle"][i])
			omega.append(float(p["omega"][i]) * firmness * sqrt(1.0 - part + part * pow(float(p["tighten"]), tense - made)))
		var decay := minf(p["decay"] / settling * (1.0 + tense) / (1.0 + made) if part_of_muscle(p) else p["decay"] / settling, 0.999 * omega[0])
		var e := exp(-decay * dt)
		var values := PackedFloat64Array()
		var r := 0.0
		for i in x.size():
			var o := omega[i]
			var w := sqrt(maxf(o * o - decay * decay, 1e-9))
			var c := cos(w * dt)
			var s := sin(w * dt) / w
			var x0 := x[i]
			var v0 := v[i] + amount * float(p["amount"]) * (p["push"][i] as Vector3).dot(blow)
			x[i] = e * (x0 * (c + decay * s) + v0 * s)
			v[i] = e * (v0 * (c - decay * s) - o * o * x0 * s)
			values.append(x[i] * float(p["size"][i]) / float(p["limit"]))
			r += values[i] * values[i]
		p["x"] = x
		p["v"] = v
		r = sqrt(r)
		var scale := tanh(r) / r if r > 1e-9 else 1.0
		for target in p["targets"]:
			for i in values.size():
				(target[0] as MeshInstance3D).set_blend_shape_value(target[1] + i, values[i] * scale)


func part_of_muscle(p: Dictionary) -> bool:
	return float(p["muscle"][0]) > 0.0


func _first(node: Node, type: String) -> Node:
	if node.is_class(type):
		return node
	for child in node.get_children():
		var found := _first(child, type)
		if found:
			return found
	return null
