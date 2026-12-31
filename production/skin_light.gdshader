shader_type spatial;
// Light under skin: a soft, warm edge of the shadow, and light through ears and fingers.  Runs in every renderer of Godot 4.
// UV2 comes from skin_light: x thickness, y curvature.  The tables hold square roots.  Expects one sun (DirectionalLight3D).
uniform sampler2D albedo_map : source_color, hint_default_white, filter_linear_mipmap, repeat_enable;
uniform vec4 albedo_color : source_color = vec4(1.0);
uniform sampler2D edge_table : filter_linear, repeat_disable;
uniform sampler2D through_table : filter_linear, repeat_disable;
uniform vec3 skin_albedo = vec3(0.4, 0.22, 0.18);          // what the tables were made for, linear
uniform float softness : hint_range(0.0, 20.0) = 1.0;      // above 1: a wider, warmer edge than real skin
uniform float thickness_scale : hint_range(0.05, 2.0) = 1.0; // below 1: more light through ears and fingers
uniform float through_strength : hint_range(0.0, 5.0) = 1.0;
uniform vec3 sun_direction = vec3(0.0);                    // towards the sun, set by skin_light.gd
uniform float skin_roughness : hint_range(0.05, 1.0) = 0.45;
uniform float skin_specular : hint_range(0.0, 1.0) = 0.35;
uniform bool anime = false;                                // two flat tones instead of a smooth fall-off
uniform vec3 shadow_tint : source_color = vec3(0.86, 0.70, 0.68);
uniform vec3 warm_tint : source_color = vec3(1.0, 0.79, 0.71);
uniform float edge_width : hint_range(0.001, 0.5) = 0.03;
varying float thickness_at;
varying float curvature_at;

void fragment() {
	vec4 colour = texture(albedo_map, UV) * albedo_color;
	ALBEDO = colour.rgb;
	ROUGHNESS = skin_roughness;
	SPECULAR = skin_specular;
#if CURRENT_RENDERER == RENDERER_COMPATIBILITY
	// This renderer adds the sun to the finished picture; with the light around on top, both flat tones would turn white.
	if (anime) {
		AO = 0.0;
	}
#endif
	float thick = UV2.x / max(1.0 - UV2.x, 1e-4) * HALF_THICKNESS;
	float bend = UV2.y / max(1.0 - UV2.y, 1e-4) * softness;
	thickness_at = thick * thickness_scale / (thick * thickness_scale + HALF_THICKNESS);
	curvature_at = bend / (bend + 1.0);
	if (dot(sun_direction, sun_direction) > 0.0) {
		// The shadow is asked for where the light enters, so the body does not shade its own glow, other things still do.
		vec3 sun = normalize((VIEW_MATRIX * vec4(sun_direction, 0.0)).xyz);
		float c = dot(NORMAL, sun);
		LIGHT_VERTEX = VERTEX + sun * (0.006 + smoothstep(0.0, 0.35, -c) * min(thick, 0.03) / max(-c, 0.35));
	}
}

void light() {
	float c = dot(NORMAL, LIGHT);
	vec2 size = vec2(textureSize(edge_table, 0));
	vec3 edge = texture(edge_table, (vec2(c * 0.5 + 0.5, curvature_at) * (size - 1.0) + 0.5) / size).rgb;
	edge *= edge;
	size = vec2(textureSize(through_table, 0));
	vec3 through = texture(through_table, vec2((thickness_at * (size.x - 1.0) + 0.5) / size.x, 0.5)).rgb;
	through *= through / skin_albedo * max(-c, 0.0) * through_strength;
	float open = ATTENUATION;
#if CURRENT_RENDERER == RENDERER_COMPATIBILITY
	// This renderer knows no other place for the shadow, so the glow of the sun is not shaded at all there.
	if (LIGHT_IS_DIRECTIONAL && c < 0.0) {
		open = 1.0;
	}
#endif
	if (anime) {
		// Shadow, a narrow warm band where light runs on under the skin, light.
		float band = 0.03 * softness;
		float warm = smoothstep(-band - edge_width, -band + edge_width, c) * smoothstep(0.0, 0.3, open);
		vec3 tone = mix(mix(shadow_tint, warm_tint, softness > 0.0 ? warm : 0.0), vec3(1.0), smoothstep(-edge_width, edge_width, c) * open);
		DIFFUSE_LIGHT += (tone + through * open) * LIGHT_COLOR / PI;
	} else {
		DIFFUSE_LIGHT += (edge + through) * open * LIGHT_COLOR / PI;
		vec3 h = normalize(LIGHT + VIEW);
		float a2 = pow(ROUGHNESS, 4.0);
		float nh = max(dot(NORMAL, h), 0.0);
		float q = nh * nh * (a2 - 1.0) + 1.0;
		float f0 = 0.08 * skin_specular;
		float f = f0 + (1.0 - f0) * pow(1.0 - max(dot(h, VIEW), 0.0), 5.0);
		SPECULAR_LIGHT += a2 / (PI * q * q) * f * 0.25 / max(pow(max(dot(LIGHT, h), 0.0), 2.0), 0.1) * max(c, 0.0) * ATTENUATION * LIGHT_COLOR;
	}
}
