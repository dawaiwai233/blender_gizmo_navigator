import bpy, traceback, addon_utils
import sys
c=bpy.context
c.preferences.view.show_splash=False
c.preferences.use_preferences_save=False
log=sys.stdout
def info(*a): print(*a, file=log, flush=True)
def event(key='MOUSEMOVE',value='NOTHING',dx=0,dy=0,**mods):
    r=c.region
    c.window.event_simulate(type=key,value=value,x=r.x+r.width//2+dx,y=r.y+r.height//2+dy,**mods)
    return .09
module='bl_ext.user_default.gizmo_navigator'
def run():
    m=addon_utils.enable(module,default_set=True)
    prefs=c.preferences.addons[module].preferences
    km=m.keymap
    info(bpy.app.version_string)
    modes=[]
    def menu(self,context): modes.append(self.bl_idname)
    for cls in (bpy.types.VIEW3D_MT_object_context_menu,bpy.types.VIEW3D_MT_edit_mesh_context_menu,bpy.types.VIEW3D_PT_sculpt_context_menu):
        cls.append(menu)
    sp,rv=c.space_data,c.region_data
    rmb='RIGHTMOUSE'
    def press(): return event(rmb,'PRESS')
    def release(dx=0,dy=0):return event(rmb,'RELEASE',dx,dy)
    def esc():
        yield event('ESC','PRESS')
        yield event('ESC','RELEASE')
    def reset(): bpy.ops.preferences.gizmo_navigator_reset(action='')
    def active():return bool(m.overlay._handlers)
    yield .25
    assert prefs.key_start_rotate=='ALT+RIGHTMOUSE'
    yield event()
    yield event(rmb,'PRESS',alt=True)
    yield event(rmb,'RELEASE',alt=True)
    info('default Alt RMB',active())
    assert active()
    yield from esc()
    assert not active()
    assert bpy.ops.preferences.gizmo_navigator_record('INVOKE_DEFAULT',action='start_rotate')=={'RUNNING_MODAL'}
    yield press()
    yield release()
    yield .25
    info('record',prefs.key_start_rotate,prefs.mouse_start_rotate)
    assert prefs.key_start_rotate==rmb and prefs.mouse_start_rotate=='DRAG'
    assert km._problem(prefs,'start_zoom',rmb,'CLICK')
    wm=c.window_manager
    info('Object mode keymap',[(i.idname,i.value) for i in m.right_mouse._right_items(wm.keyconfigs.user.keymaps['Object Mode'])])
    info('popup',m.right_mouse._popup(c,'Object Mode'))
    def verify_menu(label,expected):
        modes.clear()
        yield event()
        yield press()
        yield event(dx=1)
        info(label,'before release',modes,active())
        assert not modes and not active()
        yield release(1)
        yield .18
        info(label,'after release',modes,active())
        assert modes and modes[-1]==expected and not active()
        yield from esc()
        modes.clear()
    yield from verify_menu('Object','VIEW3D_MT_object_context_menu')
    def rotate():
        before=rv.view_rotation.copy()
        yield event()
        yield press()
        yield event(dx=95,dy=-20)
        yield .15
        info('rotate drag',active(),before.dot(rv.view_rotation),modes)
        assert active() and abs(before.dot(rv.view_rotation))<.999 and not modes
        yield release(95,-20)
        assert not active() and not modes
    yield from rotate()
    r=c.region
    scale=c.preferences.system.ui_scale
    top=min([s.y for s in c.area.regions if s.alignment=='TOP' and s.height>1]+[r.y+r.height])
    edge=min([s.x for s in c.area.regions if s.alignment=='RIGHT' and s.width>1]+[r.x+r.width])
    dx=round(edge-22.5*scale)-r.x-r.width//2
    dy=round(top-(2.2*(10+c.preferences.view.gizmo_size_navigate_v3d/2)+30)*scale)-r.y-r.height//2
    rot=rv.view_rotation.copy()
    pos0=rv.view_location.copy()
    yield event(dx=dx,dy=dy)
    yield event(rmb,'PRESS',dx,dy)
    yield event(dx=dx-50,dy=dy)
    yield release(dx-50,dy)
    info('hand',rot.dot(rv.view_rotation),(rv.view_location-pos0).length)
    assert abs(rot.dot(rv.view_rotation))>.99999 and (rv.view_location-pos0).length>.01
    yield event()
    bpy.ops.transform.translate('INVOKE_DEFAULT')
    yield event(dx=32)
    yield press()
    yield release()
    info('transform cancel',modes,active())
    assert not active() and not modes
    bpy.ops.object.mode_set(mode='EDIT')
    yield .25
    yield from verify_menu('Edit','VIEW3D_MT_edit_mesh_context_menu')
    yield from rotate()
    bpy.ops.object.mode_set(mode='OBJECT')
    yield .24
    reset()
    prefs.key_start_pan=rmb
    yield .25
    pos=rv.view_location.copy()
    yield event()
    yield press()
    yield event(dx=80)
    yield .14
    info('pan',active(),(rv.view_location-pos).length)
    assert active() and (rv.view_location-pos).length>.01
    yield from esc()
    yield release(80)
    assert not active() and (rv.view_location-pos).length<.0001 and not modes
    reset()
    prefs.key_start_zoom=rmb
    prefs.zoom_mode='ZOOM'
    sp.lens=50
    c.preferences.inputs.view_zoom_axis='VERTICAL'
    yield .25
    for cam in (False,True):
        if cam:
            rv.view_perspective='CAMERA'
            yield .35
        lens=c.scene.camera.data if cam else sp
        lens.lens=50
        yield event()
        yield press()
        yield event(dy=160)
        yield .1
        yield release(0,160)
        info('lens',cam,lens.lens)
        assert abs(lens.lens-100)<.001 and not modes
    rv.view_perspective='PERSP'
    reset()
    yield .25
    assert len(km._shortcut_items)==5
    yield event()
    yield press()
    info('restored immediate menu',modes)
    assert modes
    yield release()
    yield from esc()
    prefs.key_start_rotate=rmb
    yield .25
    bpy.ops.object.mode_set(mode='SCULPT')
    yield .45
    info('Sculpt panel',m.right_mouse._popup(c,'Sculpt'),bpy.ops.brush.stencil_control.poll())
    yield from verify_menu('Sculpt','VIEW3D_PT_sculpt_context_menu')
    yield from rotate()
    bpy.ops.object.mode_set(mode='OBJECT')
    yield .3
    prefs.mouse_start_rotate='CLICK'
    prefs.mouse_start_pan='DRAG'
    prefs.key_start_pan=rmb
    yield .2
    assert km._right_action(prefs)=='start_pan'
    assert prefs.mouse_start_rotate=='CLICK'
    assert km._problem(prefs,'start_zoom',rmb,'DRAG')
    km_obj=wm.keyconfigs.addon.keymaps.new(name='Object Mode',space_type='EMPTY',region_type='WINDOW')
    custom=km_obj.keymap_items.new('wm.call_menu',rmb,'PRESS',head=True)
    custom.properties.name='VIEW3D_MT_add'
    yield .25
    assert m.right_mouse._popup(c,'Object Mode') is None
    km_obj.keymap_items.remove(custom)
    yield .25
    assert m.right_mouse._popup(c,'Object Mode')
    info('custom RMB pass-through and legacy Drag priority OK')
    reset()
    addon_utils.disable(module,default_set=True)
    info('PASS')
seq=run()
def tick():
    try:
        w=c.window_manager.windows[0]
        a=next(a for a in w.screen.areas if a.type=='VIEW_3D')
        r=next(r for r in a.regions if r.type=='WINDOW')
        with c.temp_override(window=w,area=a,region=r):return next(seq)
    except StopIteration:pass
    except Exception:traceback.print_exc(file=log)
    log.flush()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(tick,first_interval=.85)
