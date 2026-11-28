from bezel_builder import cfgfile


def test_ra_set_preserves_other_lines():
    text = '# my settings\nvideo_shader = "crt.slangp"\ninput_overlay_enable = "false"\n'
    new, prev = cfgfile.ra_set(text, {"input_overlay_enable": "true", "input_overlay": "/x.cfg"})
    assert new.startswith('# my settings\nvideo_shader = "crt.slangp"\n')
    assert cfgfile.ra_parse(new) == {"video_shader": "crt.slangp", "input_overlay_enable": "true",
                                     "input_overlay": "/x.cfg"}
    assert prev == {"input_overlay_enable": "false", "input_overlay": None}


def test_ra_set_remove_and_duplicates():
    text = 'a = "1"\nb = "2"\na = "3"\n'
    new, prev = cfgfile.ra_set(text, {"a": None})
    assert cfgfile.ra_parse(new) == {"b": "2"} and prev["a"] == "3"


def test_ini_set_existing_section_and_others_untouched():
    text = "[Main]\nApplyGameSettings = true\n\n[GPU]\nResolutionScale = 4\n"
    new, prev = cfgfile.ini_set(text, "GPU", {"ResolutionScale": "6", "PGXPEnable": "true"})
    assert cfgfile.ini_get_section(new, "Main") == {"ApplyGameSettings": "true"}
    assert cfgfile.ini_get_section(new, "GPU") == {"ResolutionScale": "6", "PGXPEnable": "true"}
    assert prev == {"ResolutionScale": "4", "PGXPEnable": None}


def test_ini_set_new_section_then_remove():
    text = "[GPU]\nResolutionScale = 4\n"
    new, _ = cfgfile.ini_set(text, "BorderOverlay", {"PresetName": "Custom", "ImagePath": "/a.png"})
    assert cfgfile.ini_get_section(new, "BorderOverlay") == {"PresetName": "Custom", "ImagePath": "/a.png"}
    back, _ = cfgfile.ini_set(new, "BorderOverlay", {"PresetName": None, "ImagePath": None})
    assert cfgfile.ini_remove_empty_section(back, "BorderOverlay") == text


def test_ini_keys_added_before_next_section():
    text = "[BorderOverlay]\nPresetName = None\n\n[Display]\nX = 1\n"
    new, _ = cfgfile.ini_set(text, "BorderOverlay", {"PresetName": "Custom", "ImagePath": "/a"})
    assert new == "[BorderOverlay]\nPresetName = Custom\nImagePath = /a\n\n[Display]\nX = 1\n"
