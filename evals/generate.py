#!/usr/bin/env python3
"""Create synthetic decision sheets, separating model prompts from the scoring key.

Run: python3 evals/generate.py /path/to/empty-output
These diagrams exercise visual reasoning, not photographic accuracy. Never use them
as evidence. The key and the generator must stay outside the test agent's input.
"""
from __future__ import annotations

import argparse
import csv
import functools
import json
from pathlib import Path
import random

from PIL import Image, ImageDraw, ImageFont

REGISTRY = (Path(__file__).resolve().parents[1] /
            'skills/singapore-traffic-video-review/references/offence_slugs.tsv')
VARIANTS = ('positive', 'negative', 'ambiguous', 'difficult_plate', 'handoff')
EXPECTED = dict(zip(VARIANTS, ('confirm', 'discard', 'review', 'review', 'confirm')))
PARK = {'park_dbl_yel', 'park_zebra', 'ill_park', 'stop_dbl_yel_zigzag', 'park_solid_wht_div'}
JUNCTION = {'red_rt', 'lane_dis', 'dang_left_cross', 'dang_junc_chg'}
W, H = 194, 252
DARK, ROAD, PAPER, WHITE = '#0b2030', '#384859', '#ebf1f4', '#f9fdff'
YELLOW, TEAL, GREY, RED, GREEN = '#ffe159', '#18efdb', '#b5c3d1', '#ff565e', '#6cee89'


@functools.lru_cache(None)
def font(size, mono=False):
    try:
        return ImageFont.truetype('DejaVuSansMono-Bold.ttf' if mono else 'DejaVuSans-Bold.ttf', size)
    except OSError:
        return ImageFont.load_default(size=size)


def label(draw, x, y, text, size=14, colour=WHITE, mono=False, align='mm'):
    draw.text((x, y), text, font=font(size, mono), fill=colour, anchor=align)


def tag(draw, x, y, text, colour=WHITE):
    w = int(draw.textlength(text, font=font(12))) // 2 + 6
    draw.rounded_rectangle((x-w, y-10, x+w, y+10), 3, fill=DARK)
    label(draw, x, y, text, 12, colour)


def car(draw, x, y, target=True, sideways=False, brake=False, stopped=False):
    w, h = ((20, 11) if sideways else (11, 20))
    colour = TEAL if target else (RED if stopped else GREY)
    draw.rounded_rectangle((x-w, y-h, x+w, y+h), 5, colour, DARK, 2)
    if sideways:
        draw.rectangle((x-12, y-7, x-8, y+7), DARK)
        draw.rectangle((x+8, y-7, x+12, y+7), DARK)
    else:
        draw.rectangle((x-7, y-12, x+7, y-7), DARK)
        draw.rectangle((x-7, y+9, x+7, y+12), DARK)
    if target:
        draw.ellipse((x-3, y-3, x+3, y+3), DARK)
    if brake:
        for z in (x-7, x+7):
            draw.ellipse((z-3, y+h-6, z+3, y+h), RED)


def cover(d, box):
    d.rectangle(box, '#7e8796', DARK)
    x1, y1, x2, y2 = box
    for x in range(x1+3, x2-3, 7):
        d.line((x, y1+2, x-2, y2-2), '#a9b1bf', 2)
    label(d, (x1+x2)//2, (y1+y2)//2, '?', 18)


def arrow(d, x, y, turn=False):
    d.line((x, y+15, x, y-8), WHITE, 4)
    if turn:
        d.line((x, y-8, x+13, y-8), WHITE, 4)
        d.polygon([(x+20, y-8), (x+10, y-16), (x+10, y)], WHITE)
    else:
        d.polygon([(x, y-17), (x-8, y-5), (x+8, y-5)], WHITE)


def scene(slug, variant, i):
    neg, amb = variant == 'negative', variant == 'ambiguous'
    im = Image.new('RGB', (W, H), '#6b8d80')
    d = ImageDraw.Draw(im)
    d.rectangle((20, 0, 173, H), ROAD)
    for x in (20, 173):
        d.line((x, 0, x, H), '#d5dadd', 2)
    if slug in JUNCTION:
        d.rectangle((0, 66, W, 139), ROAD)
        for x in (0, 173):
            for y in (66, 139):
                d.line((x, y, x+20, y), WHITE, 2)
    for y in range(0, H, 24):
        if slug in JUNCTION and 59 < y < 140:
            continue
        if slug not in ('park_solid_wht_div', 'unsafe_overtake', 'obstruct_traffic', 'full_bus'):
            d.line((97, y, 97, y+11), WHITE, 3)
    if slug in PARK:
        if slug == 'park_solid_wht_div':
            d.line((97, 0, 97, H), WHITE, 4)
        elif slug == 'park_dbl_yel':
            for x in (26, 32):
                d.line((x, 0, x, H), YELLOW, 3)
        elif slug in ('stop_dbl_yel_zigzag', 'park_zebra'):
            zebra = slug == 'park_zebra'
            for x in ((27,) if zebra else (25, 32)):
                d.line([(x+9*(k % 2), 49+14*k) for k in range(16)],
                       WHITE if zebra else YELLOW, 3)
            if zebra:
                for x in range(26, 170, 16):
                    d.rectangle((x, 10, x+8, 43), WHITE)
        else:
            tag(d, 75, 20, 'NO PARKING', RED)
            tag(d, 75, 42, 'THIS SIDE')
        # Fixed green kerb and lamppost distinguish stationary vehicles from through travel.
        d.ellipse((3, 128, 16, 141), WHITE, DARK, 2)
        car(d, 54, [226, 180, 136, 88, 24][i] if neg else 134)
        if amb:
            if slug == 'park_solid_wht_div':
                cover(d, (79, 0, 114, H))
            elif slug == 'ill_park':
                cover(d, (20, 2, 148, 57))
            else:
                cover(d, (19, 0, 40, H))
                if slug == 'park_zebra':
                    cover(d, (18, 0, 174, 47))
    elif slug == 'red_rt':
        d.line((98, 151, 171, 151), WHITE, 5)
        arrow(d, 134, 198, True)
        colour = GREEN if neg else RED
        tag(d, 101, 25, 'RIGHT  ' + ('GREEN' if neg else 'RED'), colour)
        if amb:
            cover(d, (25, 11, 174, 41))
        car(d, [134, 134, 134, 140, 172][i], [227, 178, 139, 105, 105][i],
            sideways=i >= 3)
    elif slug == 'lane_dis':
        arrow(d, 134, 183)
        if amb:
            cover(d, (108, 152, 164, 205))
        car(d, 134 if neg else [134, 134, 134, 145, 172][i],
            [224, 161, 107, 63, 24][i] if neg else [224, 161, 109, 104, 104][i],
            sideways=not neg and i >= 3)
    elif slug in ('dang_left_cross', 'dang_junc_chg'):
        left = slug == 'dang_left_cross'
        car(d, 56, [200, 161, 147, 147, 147][i] if not neg else [200, 158, 115, 69, 24][i],
            False, brake=not neg and i >= 2)
        x = 136 if neg else ([136, 117, 79, 49, 21] if left else [136, 136, 97, 57, 57])[i]
        y = ([211, 150, 107, 99, 99] if left and not neg else [211, 150, 102, 68, 23])[i]
        car(d, x, y, sideways=left and not neg and i >= 2)
        if not neg and i >= 2:
            tag(d, 56, 186, 'BRAKING', RED)
        if amb and i in (1, 2, 3):
            cover(d, (18, 48, 175, 210))
    elif slug == 'full_bus':
        for x, colour in ((93, YELLOW), (99, RED)):
            d.line((x, 0, x, H), colour, 4)
        for y in (37, 208):
            label(d, 55, y, 'BUS', 18, YELLOW)
        car(d, 56, 223-49*i)
    elif slug == 'road_hog':
        tag(d, 52, 19, 'LIMIT 90')
        tag(d, 135, 19, 'LANE 1')
        if neg:
            for y in (54, 99):
                car(d, 135, y, False, brake=True)
        car(d, 135, 150)
        car(d, 135, 229-6*i, False)
        if amb:
            cover(d, (21, 32, 173, 124))
    elif slug == 'cross_chev':
        d.polygon([(90, 251), (100, 251), (149, 0), (42, 0)], '#273746', WHITE, 3)
        for y in range(7, 241, 21):
            a = max(2, 50-y//5)
            d.line([(95-a, y), (95, y+13), (95+a, y)], WHITE, 4)
        car(d, [139, 148, 153, 157, 160][i] if neg else [139, 126, 100, 85, 71][i], 225-i*49)
        if amb and i >= 2:
            cover(d, (25, 0, 172, 155))
    elif slug == 'driv_skills':
        car(d, 135 if neg else 97, 225-49*i)
        if amb:
            cover(d, (77, 0, 117, H))
    elif slug == 'obstruct_traffic':
        d.rectangle((20, 0, 64, H), '#728d83')
        d.rectangle((130, 0, 173, H), '#728d83')
        tag(d, 97, 14, 'GREEN', GREEN)
        if neg:
            for y in (48, 93):
                car(d, 97, y, False, brake=True)
        if amb:
            cover(d, (55, 25, 141, 116))
        car(d, 97, 142)
        car(d, 97, max(189, 230-15*i), False, brake=True)
    elif slug == 'unsafe_overtake':
        d.line((171, H, 169, 158, 111, 29, 110, 0), YELLOW, 5)
        d.polygon([(171, H), (169, 158), (111, 29), (110, 0), (W, 0), (W, H)], '#849788')
        car(d, 56, [148, 134, 119, 113, 113][i] if not neg else [148, 119, 92, 67, 23][i],
            False, brake=not neg and i >= 3)
        car(d, 56 if neg else [56, 118, 123, 88, 57][i],
            [224, 192, 165, 137, 92][i] if neg else [224, 172, 116, 76, 26][i])
        if not neg and i >= 3:
            tag(d, 58, 154, 'BRAKING', RED)
        if amb and i in (1, 2, 3):
            cover(d, (19, 40, 175, 210))
    else:
        raise ValueError(slug)
    return im


def context(slug, variant):
    if slug in PARK:
        return 'Fixed view. Kerb post at left. No queue, loading, passengers, pedestrian or emergency.'
    if slug == 'full_bus':
        day = {'negative': 'Sun 08 Feb 2026', 'ambiguous': 'Date obscured'}.get(variant, 'Tue 10 Feb 2026')
        return f'{day} at 15:40 SGT. Full-day lane. Private car. No turn or exemption.'
    if slug == 'road_hog':
        return 'Vehicle-relative view, 40 s. Verified B1: 10 intervals every 10 s at target wheels. No exit or turn.'
    if slug == 'obstruct_traffic':
        return 'One through lane, 40 s. No breakdown, turn, loading or pedestrian. Rear car waits.'
    if slug == 'unsafe_overtake':
        return 'Single lane narrows at yellow edge. Grey brake lamps light on deceleration. Travel is upwards.'
    if slug in ('dang_left_cross', 'dang_junc_chg'):
        return 'Junction across the middle. Grey brake lamps light on deceleration. Travel is upwards.'
    if slug == 'cross_chev':
        return 'Fixed view of a painted island. Cars travel upwards.'
    if slug == 'red_rt':
        return 'Right-turn arrow governs the target. White bar is the stop line. Signal unchanged throughout.'
    if slug == 'lane_dis':
        return 'The painted arrow in the approach lane gives its only permitted direction. Travel is upwards.'
    return 'Two clear lanes. Cars travel upwards. Lane markings are fixed. No turn, obstruction or merge.'


def make_sheet(case_id, slug, variant, plate):
    sheet = Image.new('RGB', (1010, 403), PAPER)
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((0, 0, 1010, 35), DARK)
    label(draw, 12, 17, f'SYNTHETIC   {case_id}    /    {slug}', 16, WHITE, align='lm')
    label(draw, 997, 17, 'Teal target  |  Stripes with ? = hidden  |  Time in seconds', 14, TEAL, align='rm')
    label(draw, 12, 52, context(slug, variant), 15, DARK, align='lm')
    dt = 30 if slug in PARK and variant != 'negative' else 10 if slug in ('road_hog', 'obstruct_traffic') else 1
    for i in range(5):
        x = 8 + i*200
        handoff = variant == 'handoff' and i >= 3
        clip = 'B' if handoff else 'A'
        t = (i-3 if handoff else i)*dt
        draw.rectangle((x, 71, x+W-1, 94), DARK)
        label(draw, x+W/2, 82, f'{clip}  {t:03}s   elapsed {i*dt}s', 13, mono=True)
        sheet.paste(scene(slug, variant, i), (x, 95))
        tag_text = '########' if handoff or variant == 'difficult_plate' else plate
        draw.rectangle((x, 347, x+W-1, 377), DARK)
        label(draw, x+W/2, 362, tag_text, 22, YELLOW, mono=True)
    label(draw, 12, 390, 'Target plate views below each frame. # = obscured. A/B clips are contiguous. Teal dot-marked car is tracked throughout.',
          13, DARK, align='lm')
    return sheet


def plate_for(number):
    # Reserved synthetic label for this exercise only. The final letter obeys
    # the same check as the skill so arithmetic cannot identify the case type.
    nums = [19, 20, *map(int, str(number))]
    check = sum(x*y for x, y in zip(nums, [9, 4, 5, 4, 3, 2]))
    return 'TST' + str(number) + 'AZYXUTSRPMLKJHGEDCB'[check % 19]


def generate(out, seed=37):
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise SystemExit('Use an empty directory to protect existing work.')
    with REGISTRY.open(encoding='utf-8') as registry:
        slugs = [r['slug'] for r in csv.DictReader(registry, delimiter='\t')]
    rng = random.Random(seed)
    pairs = [(s, v) for s in slugs for v in VARIANTS]
    rng.shuffle(pairs)
    ids = rng.sample(range(1 << 24), len(pairs))
    numbers = rng.sample(range(1000, 10000), len(pairs))
    prompts, keys = [], []
    for (slug, variant), number, k in zip(pairs, numbers, ids):
        case_id, plate = f'V{k:06X}', plate_for(number)
        sheet = make_sheet(case_id, slug, variant, plate)
        sheet.save(out / f'{case_id}.png')
        prompts.append(dict(id=case_id, slug=slug, prompt=f'Assess the teal target for {slug} only.'))
        keys.append(dict(id=case_id, slug=slug, variant=variant,
                         decision=EXPECTED[variant], plate='' if variant == 'difficult_plate' else plate))
    for name, items in [('prompts', prompts), ('key', keys)]:
        (out / (name + '.json')).write_text(json.dumps(items, indent=2) + '\n', encoding='utf-8')
    print(f'{len(keys)} synthetic sheets in {out}. Withhold key.json and generator from test agents.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--seed', type=int, default=37)
    args = p.parse_args()
    generate(args.output, args.seed)
