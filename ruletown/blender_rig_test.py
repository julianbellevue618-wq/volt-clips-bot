"""Generate a tiny, silent Blender armature test; no network or publishing.

Run with Blender 3.6+:
  blender --background --python ruletown/blender_rig_test.py -- /tmp/ruletown-frames
Outputs 24 PNG frames at 6 fps. FFmpeg may then combine them into a video.
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    return mat


def cube(name, location, dimensions, mat):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    return obj


def bone_mesh(name, location, dimensions, mat, armature, bone):
    obj = cube(name, location, dimensions, mat)
    group = obj.vertex_groups.new(name=bone)
    group.add(list(range(len(obj.data.vertices))), 1.0, 'REPLACE')
    modifier = obj.modifiers.new('Armature', 'ARMATURE')
    modifier.object = armature
    return obj


def build_scene(output):
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    arm = bpy.context.object
    arm.name = 'GraceRig'
    bones = arm.data.edit_bones
    bones.remove(bones[0])

    def bone(name, head, tail, parent=None):
        item = bones.new(name)
        item.head, item.tail = head, tail
        if parent:
            item.parent = bones[parent]
        return item

    bone('torso', (0, 0, 1.1), (0, 0, 2.3))
    bone('head', (0, 0, 2.3), (0, 0, 3.0), 'torso')
    for side, x in [('L', -.65), ('R', .65)]:
        bone('arm.' + side, (x, 0, 2.15), (x, 0, 1.25), 'torso')
        leg_x = -.25 if side == 'L' else .25
        bone('leg.' + side, (leg_x, 0, 1.1), (leg_x, 0, .15), 'torso')
    bpy.ops.object.mode_set(mode='OBJECT')

    shirt = material('Teal shirt', (.08, .65, .72))
    skin = material('Skin', (.78, .48, .32))
    pants = material('Blue trousers', (.08, .16, .48))
    hair = material('Brown hair', (.13, .065, .045))
    eyes = material('Eyes', (.025, .02, .035))
    bone_mesh('Torso', (0, 0, 1.7), (1.05, .48, 1.15), shirt, arm, 'torso')
    bone_mesh('Head', (0, 0, 2.72), (.78, .56, .78), skin, arm, 'head')
    bone_mesh('Hair', (0, 0, 3.13), (.85, .6, .18), hair, arm, 'head')
    for x in (-.19, .19):
        bone_mesh('Eye', (x, -.292, 2.77), (.09, .035, .11), eyes, arm, 'head')
    for side, sign in [('L', -1), ('R', 1)]:
        bone_mesh('Arm.' + side, (sign*.65, 0, 1.70), (.28, .4, .9), skin, arm, 'arm.' + side)
        bone_mesh('Leg.' + side, (sign*.25, 0, .62), (.38, .44, .96), pants, arm, 'leg.' + side)

    # Armature bones drive the rigid pieces through vertex weights.
    for name, amplitude in [('arm.L', .5), ('arm.R', -.5), ('leg.L', -.22), ('leg.R', .22), ('head', .10)]:
        pose = arm.pose.bones[name]
        pose.rotation_mode = 'XYZ'
        axis = 1 if name == 'head' else 0
        for frame, factor in [(1, 0), (7, 1), (13, 0), (19, -1), (24, 0)]:
            pose.rotation_euler[axis] = amplitude * factor
            pose.keyframe_insert(data_path='rotation_euler', frame=frame)

    ground = material('Ground', (.24, .52, .25))
    cube('Ground', (0, 0, -.13), (20, 20, .2), ground)
    left = material('Peach house', (.8, .35, .32))
    right = material('Purple house', (.4, .3, .68))
    cube('House left', (-2.2, 1.5, 1), (1.4, 1.2, 2), left)
    cube('House right', (2.2, 1.8, 1.25), (1.4, 1.2, 2.5), right)

    bpy.ops.object.light_add(type='AREA', location=(-3, -4, 7))
    bpy.context.object.data.energy = 700
    bpy.context.object.data.shape = 'DISK'
    bpy.context.object.data.size = 5
    bpy.ops.object.camera_add(location=(4, -9, 4.2))
    camera = bpy.context.object
    camera.rotation_euler = (Vector((0, 0, 1.7)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera.data.type = 'ORTHO'
    camera.data.ortho_scale = 4.6

    scene = bpy.context.scene
    scene.camera = camera
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 8
    scene.render.resolution_x = 270
    scene.render.resolution_y = 480
    scene.render.resolution_percentage = 100
    scene.render.fps = 6
    scene.frame_start, scene.frame_end = 1, 24
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = str(output / 'frame_')
    scene.world.color = (.3, .4, .55)
    return scene


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(args) != 1:
        raise SystemExit('Expected one output directory after --')
    output = Path(args[0]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    build_scene(output)
    bpy.ops.render.render(animation=True)


if __name__ == '__main__':
    main()
