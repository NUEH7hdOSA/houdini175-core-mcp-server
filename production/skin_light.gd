extends Node
## Puts the skin_light material on the skin of a model and keeps the direction of the sun up to date.
## Add this node to the scene, choose sun, model and material (skin_light.tres); or call apply(model, material) of this script.
## The same file serves every model: which materials are skin is kept in skin_light.tres.

@export var sun: DirectionalLight3D
@export var model: Node3D
@export var material: ShaderMaterial
var _made: Array[ShaderMaterial] = []


func _ready() -> void:
	if model and material:
		_made = apply(model, material)


func _process(_delta: float) -> void:
	if sun:
		for each in _made:
			each.set_shader_parameter("sun_direction", sun.global_basis.z)


static func apply(root: Node, base: ShaderMaterial) -> Array[ShaderMaterial]:
	var made: Array[ShaderMaterial] = []
	var names: PackedStringArray = base.get_meta("skin_materials", PackedStringArray())
	var found: Array[Node] = root.find_children("*", "MeshInstance3D", true, false)
	if root is MeshInstance3D:
		found.append(root)
	for node in found:
		var item := node as MeshInstance3D
		for k in item.mesh.get_surface_count():
			if item.mesh.surface_get_arrays(k)[Mesh.ARRAY_TEX_UV2] == null:
				continue
			var old := item.get_active_material(k)
			if not names.is_empty() and (old == null or not names.has(old.resource_name)):
				continue
			var fresh := base.duplicate() as ShaderMaterial
			if old is BaseMaterial3D:
				fresh.set_shader_parameter("albedo_color", old.albedo_color)
				if old.albedo_texture:
					fresh.set_shader_parameter("albedo_map", old.albedo_texture)
			item.set_surface_override_material(k, fresh)
			made.append(fresh)
	return made
