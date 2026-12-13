"""Courtyard indicators that remain visible with the bottom scroll folded."""


def login_notice(image, read_line):
    if image.shape[:2] != (720, 1280):
        return None
    if image[120:450:5, 195:1074:5].mean() > 185 and image[487:511, 420:880].mean() > 205:
        title, score = read_line(image[57:105, 496:784])
        if score >= 0.65 and '个性化内容推荐' in title:
            return 'privacy'
    if image[250:430:5, 480:880:5].mean() > 145 and image[487:511, 420:880].mean() < 75:
        hint, score = read_line(image[465:501, 540:740])
        if score >= 0.55 and '点击任意位置' in hint:
            return 'guide'
    return None


def courtyard_header(task):
    from tasks.Component.GeneralBuff.assets import GeneralBuffAssets
    from tasks.DailyTrifles.assets import DailyTriflesAssets

    image = task.device.image
    # Normalized template matching alone also accepts icons behind dark overlays.
    return (image.shape[:2] == (720, 1280)
            and image[32:78, 363:395].mean() > 130
            and image[18:46, 1138:1171].mean() > 115
            and task.appear(GeneralBuffAssets.I_BUFF_1)
            and task.appear(DailyTriflesAssets.I_DT_HARVEST_MAIL_COPY2, threshold=0.75))


def needs_scroll(task):
    if task.appear(task.I_MAIN_GOTO_SHIKIGAMI_RECORDS):
        return False
    if not (task.appear(task.I_CHECK_MAIN) or courtyard_header(task)):
        return False
    # Don't fold an already open menu when only the records icon is obscured.
    return not (task.appear(task.I_MAIN_GOTO_FRIENDS) or task.appear(task.I_MAIN_GOTO_DAILY))
