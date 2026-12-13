"""Courtyard indicators that remain visible with the bottom scroll folded."""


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
