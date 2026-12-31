"""The light under skin, as two small tables a shader looks up.  No Houdini, no numpy.  Python 3 (parent).

Skin is taken as three layers (epidermis with melanin, a layer full of small blood vessels, the deep dermis).  The diffusion
equation is solved through them per spatial frequency, where each layer has a closed form; on a ball the frequencies are those of
the spherical harmonics.  The method and its numbers follow symplect3d (MIT, see LICENSE-NOTICE.md); the optical formulas are
those of S. L. Jacques, Skin Optics, and the haemoglobin spectra those of S. Prahl, both omlc.org.

  albedo      what flat skin returns of white light (linear rgb)
  edge        light that leaves a point, by the cosine to the sun and the mean curvature, over the albedo: how far the light
              runs on past the edge of the shadow
  through     the share of light that passes a body of some thickness: ears, fingers
"""
import math

BOUNDARY = 5.897            # fluence over outward flux below the surface at a refractive index of 1.4
DEGREE = 128                # harmonics summed one by one; a closure stands in for the rest
COSINES, CURVATURES, THICKNESSES = 128, 32, 128
CURVATURE_HALF, THICKNESS_HALF = 250., 2e-3     # 1/m and m: half of the table lies below them
BANDS = (((600., 3200., 14677.2), (620., 942., 6509.6), (640., 442., 4345.2)),
         ((530., 39956.8, 39036.4), (550., 43016., 53412.), (570., 44496., 45072.)),
         ((450., 62816., 103292.), (460., 44480., 23388.8), (470., 33209.2, 16156.4)))   # nm, oxygenated, not: 1/(cm M)
LIGHT = {'melanin': .038, 'blood': .035, 'deep_blood': .002, 'oxygen': .75, 'epidermis': 60e-6}
SKINS = {'light': LIGHT, 'blushing': dict(LIGHT, blood=.10), 'medium': dict(LIGHT, melanin=.135), 'dark': dict(LIGHT, melanin=.305)}


def layers(skin, band):
    """[(thickness m, absorption 1/m, reduced scattering 1/m)] from the surface down."""
    nm, with_oxygen, without = band
    blood = math.log(10) * (without + (with_oxygen - without) * skin['oxygen']) * 150. / 64500.
    melanosome = 6.6e11 * nm ** -3.33
    bloodless = .244 + 85.3 * math.exp(-(nm - 154.) / 66.2)
    scattering = (2e5 * nm ** -1.5 + 2e12 * nm ** -4) * 100.
    mixed = lambda share, pigment: (bloodless + (pigment - bloodless) * share) * 100.
    return [(skin['epidermis'], mixed(skin['melanin'], melanosome), scattering), (140e-6, mixed(skin['blood'], blood), scattering),
            (math.inf, mixed(skin['deep_blood'], blood), scattering)]


def exitance(stack, k, backlit=False):
    """Share of the light that leaves the top, for light that varies along the surface with k (1/m); backlit: it enters from below."""
    admittance, source, beam = 1. / BOUNDARY, 0., 1.
    for h, absorption, scattering in reversed(stack):
        mu = absorption + scattering
        q = max(math.sqrt(3. * absorption * mu + k * k), 1e-6 * mu)
        g = q / (3. * mu)
        echo = (g - admittance) / (g + admittance)
        decay, fade = math.exp(-q * h), math.exp(-mu * h)
        gap = max(abs(mu - q), 1e-9 * mu)
        near = -math.expm1(-(mu + q) * h) / (mu + q)
        far = math.exp(-min(mu, q) * h) * -math.expm1(-gap * h) / gap
        norm = 1. / (1. + echo * decay * decay)
        carried = decay * (1. + echo) * source
        source = norm * (carried + beam * scattering * (far + echo * decay * near) if backlit
                         else fade * carried + scattering * (near + echo * decay * far))
        beam *= fade
        admittance = g * norm * (1. - echo * decay * decay)
    return source / (1. + BOUNDARY * admittance) + (beam if backlit else 0.)


def _slab(stack, thickness):
    """A sheet with skin on both sides."""
    rest, half = .5 * thickness, []
    for h, absorption, scattering in stack:
        h = min(h, rest)
        rest -= h
        half.append((h, absorption, scattering))
    return half + half[::-1]


def _cosine_terms(x):
    """max(0, x) as Legendre polynomials."""
    out, p, after, central = [0.] * (DEGREE + 1), 1., x, 1.
    for n in range(DEGREE + 1):
        if n == 1:
            out[n] = .5 * p
        elif n % 2 == 0:
            out[n] = p * (-1. if n % 4 == 0 else 1.) * central * (n + .5) / ((n + 2.) * (n - 1.))
            central *= (n + 1.) / (n + 2.)
        p, after = after, ((2. * n + 3.) * x * after - (n + 1.) * p) / (n + 2.)
    return out


def coded(value, half):
    """0-1 of a length or curvature, .5 at half."""
    return 1. if value == math.inf else value / (value + half)


def decoded(code, half):
    return math.inf if code >= 1. else half * code / (1. - code)


def tables(skin):
    """{'albedo': rgb, 'edge': rows by curvature of rows by cosine of rgb, 'through': [rgb]}"""
    stacks = [[layers(skin, band) for band in channel] for channel in BANDS]
    mean = lambda make: [sum(make(s) for s in channel) / len(channel) for channel in stacks]
    albedo = mean(lambda s: exitance(s, 0.))
    cosines = [2. * i / (COSINES - 1) - 1. for i in range(COSINES)]
    used = [0, 1] + list(range(2, DEGREE + 1, 2))
    terms = [[row[n] for n in used] for row in map(_cosine_terms, cosines)]
    edge = []
    for j in range(CURVATURES):
        curvature = min(decoded(j / (CURVATURES - 1.), CURVATURE_HALF), 1e7)
        at = lambda n: mean(lambda s: exitance(s, curvature * math.sqrt(n * (n + 1))))
        tail = at(2 * DEGREE)
        damping = list(zip(*[[a - b for a, b in zip(at(n), tail)] for n in used]))
        edge.append([[max(0., tail[c] * max(x, 0.) + sum(map(float.__mul__, row, damping[c]))) / albedo[c] for c in range(3)]
                     for x, row in zip(cosines, terms)])
    # Both sides together must not give more than came in.
    through = [[min(v, 1. - a) for v, a in zip(mean(lambda s: exitance(_slab(s, min(decoded(i / (THICKNESSES - 1.), THICKNESS_HALF), 1e3)), 0., True)), albedo)]
               for i in range(THICKNESSES)]
    return {'albedo': albedo, 'edge': edge, 'through': through}

