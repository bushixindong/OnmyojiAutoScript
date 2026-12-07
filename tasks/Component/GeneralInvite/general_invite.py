# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
import numpy as np

from enum import Enum
from cached_property import cached_property
from datetime import timedelta, time
from module.atom.image import RuleImage

from module.base.timer import Timer
from tasks.GameUi.assets import GameUiAssets
from tasks.base_task import BaseTask
from tasks.Component.GeneralInvite.assets import GeneralInviteAssets
from tasks.Component.GeneralInvite.config_invite import InviteConfig, FindMode
from tasks.Component.GeneralBattle.assets import GeneralBattleAssets
from module.logger import logger


class FriendList(str, Enum):
    RECENT_FRIEND = 'recent_friend'
    GUILD_FRIEND = 'guild_friend'
    FRIEND = 'friend'
    OTHER_FRIEND = 'other_friend'


class RoomType(str, Enum):
    # 房间只可以两个人的： 探索
    NORMAL_2 = 'normal_2'
    # 房间可以两三个人的： 觉醒、御魂、日轮、石距（石距是单次没有锁定阵容）
    NORMAL_3 = 'normal_3'
    # 永生之海不一样
    ETERNITY_SEA = 'eternity_sea'
    # 经验妖怪和金币妖怪
    NORMAL_5 = 'normal_5'
    # 契灵之境
    BONDLING_FAIRYLAND = 'bondling_fairyland'


class GeneralInvite(BaseTask, GeneralInviteAssets):
    timer_invite = None
    timer_wait = None
    timer_emoji = None  # 等待期间如果没有操作的话，可能会导致长时间无响应报错

    def _room_cooperation(self):
        task = getattr(self, '_battle_cooperation_task', '')
        runtime = getattr(self.config, 'cooperation_runtime', None)
        peer = runtime.peers.get(task, '') if runtime and task else ''
        return runtime, task, peer

    def screenshot(self):
        runtime, task, peer = self._room_cooperation()
        token = runtime.pending_room_check(task, peer) if peer else None
        result = super().screenshot()
        if token:
            ready = self.is_in_room(False)
            runtime.answer_room_check(task, peer, token, ready)
            logger.info(f'Cooperation: room check requested by {peer}, in room: {ready}')
        return result

    def _cooperation_rooms_ready(self):
        runtime, task, peer = self._room_cooperation()
        if not peer:
            return True
        peers = getattr(self, '_ticket_peers', ())
        if len(peers) > 1:
            tokens = getattr(self, '_cooperation_room_tokens', {})
            ready = True
            for member in peers:
                result = runtime.room_check_result(task, member, tokens[member]) if member in tokens else False
                if result is False:
                    tokens[member] = runtime.request_room_check(task, member)
                if result is not True:
                    ready = False
            self._cooperation_room_tokens = {} if ready else tokens
            if ready:
                logger.info('Cooperation: all members confirmed in team room, start challenge')
            return ready
        token = getattr(self, '_cooperation_room_token', None)
        if token:
            ready = runtime.room_check_result(task, peer, token)
            if ready is None:
                return False
            self._cooperation_room_token = None
            if ready:
                logger.info(f'Cooperation: {peer} confirmed in team room, start challenge')
                return True
        self._cooperation_room_token = runtime.request_room_check(task, peer)
        logger.info(f'Cooperation: ask {peer} to confirm team room before challenge')
        return False

    def prepare_battle_cooperation(self, task: str) -> None:
        from module.cooperation import prepare_battle_cooperation
        prepare_battle_cooperation(self, task)

    def run_invite(self, config: InviteConfig, is_first: bool = False, invite_delay: int = 30) -> bool:
        """
        队长！！身份。。。在组队界面邀请好友（ 如果开启is_first） 等待队员进入开启挑战
        请注意，返回的时候成功时是进入战斗了！！！
        如果是失败，那就是没有队友进入，然后会退出房间的界面
        :param config:
        :param is_first: 如果是第一次开房间的那就要邀请队员，其他情况等待队员进入
        :param invite_delay: 非首次等待队友时的补邀延迟(秒), 到点仍然只补邀一次
        :return:
        """
        if not self.ensure_enter():
            logger.warning('Not enter invite page')
            return False
        if is_first:
            _ = self.room_type
            self.timer_invite = Timer(20)
            self.timer_invite.start()
            self.timer_emoji = Timer(20)
            self.timer_emoji.start()
            self.ensure_room_type(len(config.friend_list.split('\n')))
            invite_ok = self.invite_friends(config)
            logger.info(f'[Invite] first invite finished: ok={invite_ok}, room_type={self.room_type}')
        else:
            self.timer_invite = Timer(invite_delay)
            self.timer_invite.start()
            self.timer_emoji = Timer(20)
            self.timer_emoji.start()
        wait_second = config.wait_time.second + config.wait_time.minute * 60
        self.timer_wait = Timer(wait_second)
        self.timer_wait.start()
        log_timer = Timer(10).start()
        logger.info(f'[Invite] run_invite loop start: is_first={is_first}, room_type={self.room_type}, wait_second={wait_second}s')
        while 1:
            self.screenshot()
            if self.timer_wait.reached():
                logger.warning(f'[Invite] Wait timeout ({wait_second}s), room_type={self.room_type}, in_room={self.is_in_room(False)}')
                return False
            if self.appear(self.I_MATCHING):
                logger.warning('Timeout, now is no room')
                return False

            in_room = self.is_in_room(False)
            if log_timer.reached_and_reset():
                logger.info(
                    f'[Invite] waiting in room: is_first={is_first}, room_type={self.room_type}, '
                    f'in_room={in_room}, elapsed={self.timer_wait.current():.1f}s/{wait_second}s'
                )
            if not in_room:
                continue

            if self.timer_emoji and self.timer_emoji.reached():
                self.timer_emoji.reset()
                self.appear_then_click(self.I_GI_EMOJI_1)
                self.appear_then_click(self.I_GI_EMOJI_2)

            # 点击挑战
            if self.room_check_can_fire(config):
                if self.click_fire() is not False:
                    return True
            if self.timer_invite and self.timer_invite.reached():
                if is_first:
                    logger.info('Invitation is triggered every 20s')
                    self.timer_invite.reset()
                else:
                    logger.info(f'Wait for {invite_delay}s and invite again')
                    # 息屏慢帧或队友结算延迟时单次补邀可能失败，保持周期重试避免永久停邀
                    self.timer_invite.reset()
                invite_success = self.invite_friends(config)
                logger.info(f'[Invite] periodic invite finished: is_first={is_first}, ok={invite_success}')
                if not is_first and self.room_type == RoomType.BONDLING_FAIRYLAND and not invite_success:
                    self._ensure_midway_bondling_invite(config)
        return False

    def _ensure_midway_bondling_invite(self, config: InviteConfig) -> None:
        """
        契灵之境中途补邀失败时，等待队伍状态稳定后再确认一次。

        打开邀请面板失败可能是队友恰好在此期间进入房间。等待 5 秒并
        刷新截图后，如果邀请位已经消失，则按队友已进入处理；如果邀请
        位仍然存在，则再执行一次邀请，避免一次识别或点击失败后直接开战。
        """
        logger.info('Midway invite failed, wait 5s and check the room again')
        sleep(5)
        self.screenshot()
        if not self.appear(self.I_ADD_1):
            logger.info('Invite button disappeared, teammate is already in the room')
            return

        logger.warning('Invite button still exists, retry invite friend')
        self.invite_friends(config)

    def room_check_can_fire(self, config: InviteConfig) -> bool:
        fire = False  # 是否开启挑战
        # 如果这个房间最多只容纳两个人（意思是只可以邀请一个人），且已经邀请一个人了，那就开启挑战
        if self.room_type == RoomType.NORMAL_2 and not self.appear(self.I_ADD_2):
            logger.info('Start challenge and this room can only invite one friend')
            fire = True
        # 如果这个房间最多容纳三个人（意思是可以邀请两个人），且设定邀请一个就开启挑战，那就开启挑战
        elif self.room_type == RoomType.NORMAL_3 and len(config.friend_list_v) == 1 and not self.appear(self.I_ADD_1):
            logger.info('Start challenge and user only invite one friend')
            fire = True
        # 如果这个房间最多容纳三个人（意思是可以邀请两个人），且设定邀请两个就开启挑战，那就开启挑战
        elif self.room_type == RoomType.NORMAL_3 and len(config.friend_list_v) == 2 and not self.appear(self.I_ADD_2):
            logger.info('Start challenge and user invite two friends')
            fire = True
        # 如果这个房间是五人的，且设定邀请一个就开启挑战，那就开启挑战
        elif self.room_type == RoomType.NORMAL_5 and len(config.friend_list_v) == 1 and not self.appear(self.I_ADD_5_1):
            logger.info('Start challenge and user only invite one friend')
            fire = True
        # 如果这个房间是五人的，且设定邀请两个就开启挑战，那就开启挑战
        elif self.room_type == RoomType.NORMAL_5 and len(config.friend_list_v) == 2 and not self.appear(self.I_ADD_5_2):
            logger.info('Start challenge and user invite two friends')
            fire = True
        # 如果是永生之海
        elif self.room_type == RoomType.ETERNITY_SEA and not self.appear(self.I_ADD_SEA):
            logger.info('Start challenge and this is lock sea')
            fire = True
        # 契灵之境(两人间但队友在一号位)
        elif self.room_type == RoomType.BONDLING_FAIRYLAND and not self.appear(self.I_ADD_1):
            logger.info('Start challenge and this is bondling fairyland')
            fire = True
        return fire

    def invite_friends(self, config: InviteConfig, open_invite: bool = True, confirm_rule: RuleImage = None) -> bool:
        """
        邀请多个好友
        :param confirm_rule: 确认规则(邀请时的点击按钮：邀请/分享/...)
        :param config: 邀请配置
        :param open_invite: 是否需要在本方法内打开邀请界面
        :return: 邀请是否成功
        """
        logger.hr('Invite friends', 2)
        if not config.friend_list_v:
            logger.warning('No friend to invite')
            return False
        logger.info(f'Need invite friend list: {config.friend_list_v}')
        if not self._open_invite_panel_if_needed(open_invite):
            # 只有确认队友已进房可直接开战时才视为无需邀请；否则明确返回 False 触发重试
            if self.room_check_can_fire(config):
                logger.info('[Invite] invite panel did not open, but teammate is already in room')
                return True
            logger.warning('[Invite] failed to open invite panel and room is not ready to fire')
            return False
        friend_class = self._read_friend_classes()
        selected_set: set[str] = set()
        match config.find_mode:
            case FindMode.RECENT_FRIEND:
                self._select_recent_mode_friends(friend_class, config.friend_list_v, selected_set)
            case FindMode.AUTO_FIND:
                self._select_auto_mode_friends(friend_class, config.friend_list_v, selected_set)
        return self._confirm_invite_and_validate(selected_set, config.friend_list_v, confirm_rule)

    def ensure_enter(self) -> bool:
        """
        确认是否进入了组队界面
        :return:
        """
        logger.info('Ensure enter invite page')
        while 1:
            self.screenshot()
            if self.appear(self.I_ADD_2):
                return True
            if self.appear(self.I_ADD_5_4):
                return True
            if self.appear(self.I_LOCK_SEA):
                return True
            if self.appear(self.I_UNLOCK_SEA):
                return True
            # 修复三人组队卡住bug，#78
            # 增加左上角协战房间判断，存在就说明在组队界面
            if self.appear(self.I_GI_IN_ROOM):
                return True
            if self.appear(self.I_MATCHING):
                return False

    # 判断是否在房间里面
    def is_in_room(self, is_screenshot: bool = True) -> bool:
        """
        判断是否在房间里面
        :return:
        """
        if is_screenshot:
            self.screenshot()
        if self.appear(GeneralInviteAssets.I_GI_EMOJI_1):
            return True
        if self.appear(GeneralInviteAssets.I_GI_EMOJI_2):
            return True
        return False

    def exit_room(self) -> bool:
        """
        退出房间
        :return:
        """
        if not self.is_in_room():
            return True
        logger.info('Exit room')
        timeout_timer = Timer(5).start()
        while True:
            self.screenshot()
            if timeout_timer.reached():
                break
            if not self.is_in_room() and \
                    not self.appear_then_click(GeneralInviteAssets.I_GI_SURE, interval=0.8) and \
                    not self.appear(self.I_BACK_YELLOW):
                return True
            if self.appear_then_click(GeneralInviteAssets.I_GI_SURE, interval=0.5):
                continue
            if not self.appear(GeneralInviteAssets.I_GI_SURE) and self.appear_then_click(self.I_BACK_YELLOW, interval=0.8):
                self.wait_until_appear(GeneralInviteAssets.I_GI_SURE, wait_time=1.8)
                continue
            if not self.appear(GeneralInviteAssets.I_GI_SURE) and self.appear_then_click(self.I_BACK_YELLOW_SEA, interval=0.8):
                self.wait_until_appear(GeneralInviteAssets.I_GI_SURE, wait_time=1.8)
                continue
        return False

    def click_fire(self):
        started = False
        while 1:
            self.screenshot()
            if not self.is_in_room(False):
                break
            if not started and not self._cooperation_rooms_ready():
                return False
            if self.appear_then_click(self.I_FIRE, interval=1):
                started = True
                continue
            if self.appear_then_click(self.I_FIRE_SEA, interval=1):
                started = True
                continue

    @property
    def room_type(self) -> RoomType | None:
        """
        房间类型检测：仅在成功识别到非 None 结果后缓存，避免息屏慢帧漏识导致永久缓存 None。
        """
        cached = getattr(self, '_room_type', None)
        if cached is not None:
            return cached
        for attempt in range(3):
            self.screenshot()
            detected = self.check_room_type(image=self.device.image)
            if detected is not None:
                self._room_type = detected
                logger.info(f'Room type: {detected}')
                return detected
            if attempt < 2:
                sleep(0.5)
        logger.warning('[Invite] Room type undetermined on 3 frames, will retry later')
        return None

    @room_type.setter
    def room_type(self, value: RoomType | None) -> None:
        self._room_type = value

    def check_room_type(self, image: np.array = None, pre_type: RoomType = None) -> RoomType | None:
        """
        检查房间类型
        :param image:
        :param pre_type: 可以先指定这个类型，如果不指定，就自动检查
        :return:
        """

        def check_3(img) -> bool:
            appear = False
            if self.I_ADD_1.match(img) and self.I_ADD_2.match(img):
                appear = True
            return appear

        def check_2(img) -> bool:
            appear = False
            if not self.I_ADD_1.match(img) and self.I_ADD_2.match(img):
                appear = True
            return appear

        def check_5(img) -> bool:
            appear = False
            if self.I_ADD_5_1.match(img) and self.I_ADD_5_2.match(img) \
                    and self.I_ADD_5_3.match(img) and self.I_ADD_5_4.match(img):
                appear = True
            return appear

        def check_eternity_sea(img) -> bool:
            appear = False
            if self.I_LOCK_SEA.match(img) or self.I_UNLOCK_SEA.match(img):
                appear = True
            return appear

        def check_bondling_fairyland(img) -> bool:
            return self.I_ADD_1.match(img) and not self.I_ADD_2.match(img)

        room_type = None
        if pre_type is not None:
            match pre_type:
                case RoomType.NORMAL_2:
                    room_type = RoomType.NORMAL_2 if check_2(image) else None
                case RoomType.NORMAL_3:
                    room_type = RoomType.NORMAL_3 if check_3(image) else None
                case RoomType.NORMAL_5:
                    room_type = RoomType.NORMAL_5 if check_5(image) else None
                case RoomType.ETERNITY_SEA:
                    room_type = RoomType.ETERNITY_SEA if check_eternity_sea(image) else None
        if room_type:
            return room_type
        if room_type is None and check_2(image):
            room_type = RoomType.NORMAL_2
            return room_type
        if room_type is None and check_3(image):
            room_type = RoomType.NORMAL_3
            return room_type
        if room_type is None and check_5(image):
            room_type = RoomType.NORMAL_5
            return room_type
        if room_type is None and check_eternity_sea(image):
            room_type = RoomType.ETERNITY_SEA
            return room_type
        if room_type is None and check_bondling_fairyland(image):
            room_type = RoomType.BONDLING_FAIRYLAND
            return room_type
        return room_type

    def ensure_room_type(self, friend_number: int = None) -> bool:
        """
        确认设定的邀请人数是否会超出房间的最大
        :param friend_number: 这个输入的是用户选项中的invite_number
        :return:  如果超出了，就返回False
        """
        if friend_number == 2:
            if self.room_type == RoomType.NORMAL_2:
                # 整个房间就可以两个人，还邀请两个 这个是报错的
                logger.error('Room can only be one people, but invite two people')
                return False
            elif self.room_type == RoomType.ETERNITY_SEA:
                # 永生之海，只能邀请一个人
                logger.error('Room can only be one people, but invite two people')
                return False
            return True
        return True

    @cached_property
    def friend_class(self) -> list[str]:
        return ['好友', '最近', '跨区', '寮友', '蔡友', '路区', '察友', '区']

    @staticmethod
    def _normalize_friend_name_text(text: str) -> str:
        if text is None:
            return ''
        return str(text).replace(' ', '').replace('　', '').strip()

    @staticmethod
    def _levenshtein_distance(a: str, b: str) -> int:
        if a == b:
            return 0
        if not a:
            return len(b)
        if not b:
            return len(a)
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            curr = [i]
            for j, cb in enumerate(b, 1):
                cost = 0 if ca == cb else 1
                curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
            prev = curr
        return prev[-1]

    @staticmethod
    def _max_fuzzy_distance(target_len: int) -> int:
        if target_len <= 2:
            return 0
        if target_len <= 5:
            return 1
        return 2

    @staticmethod
    def _box_to_area(rule, box) -> tuple[int, int, int, int]:
        rec_x = box[0, 0]
        rec_y = box[0, 1]
        rec_w = box[1, 0] - box[0, 0]
        rec_h = box[2, 1] - box[0, 1]
        return (
            int(rec_x + rule.roi[0]),
            int(rec_y + rule.roi[1]),
            int(rec_w),
            int(rec_h)
        )

    def _find_exact_friend_area(self, rule, name: str) -> tuple[int, int, int, int] | None:
        target_name = self._normalize_friend_name_text(name)
        if not target_name:
            return None

        boxed_results = rule.detect_and_ocr(self.device.image)
        if not boxed_results:
            return None

        for result in boxed_results:
            ocr_text = self._normalize_friend_name_text(result.ocr_text)
            if ocr_text != target_name:
                continue
            area = self._box_to_area(rule, result.box)
            logger.info(f'Exact match friend "{name}" in {rule.name} at {area}')
            return area
        return None

    def _find_friend_area_on_page(self, name: str):
        """
        在当前邀请页（左列 + 右列）查找目标好友：
        1. 优先精确匹配（左列命中直接返回，跳过右列）；
        2. 精确未命中时，扫描整页 8 人做分级编辑距离容错，仅在整页存在唯一最优候选时返回，避免误点。
        """
        target_name = self._normalize_friend_name_text(name)
        if not target_name:
            return None, None

        max_dist = self._max_fuzzy_distance(len(target_name))
        fuzzy_candidates = []

        for rule in (self.O_FRIEND_NAME_1, self.O_FRIEND_NAME_2):
            boxed_results = rule.detect_and_ocr(self.device.image)
            if not boxed_results:
                continue
            for result in boxed_results:
                ocr_text = self._normalize_friend_name_text(result.ocr_text)
                if not ocr_text:
                    continue
                if ocr_text == target_name:
                    area = self._box_to_area(rule, result.box)
                    logger.info(f'Exact match friend "{name}" in {rule.name} at {area}')
                    return rule, area
                if max_dist > 0 and abs(len(ocr_text) - len(target_name)) <= 1:
                    dist = self._levenshtein_distance(ocr_text, target_name)
                    if dist <= max_dist:
                        fuzzy_candidates.append((dist, ocr_text, rule, self._box_to_area(rule, result.box)))

        if fuzzy_candidates:
            best_dist = min(item[0] for item in fuzzy_candidates)
            best_matches = [item for item in fuzzy_candidates if item[0] == best_dist]
            if len(best_matches) == 1:
                dist, ocr_text, rule, area = best_matches[0]
                logger.info(
                    f'Fuzzy match friend "{name}" -> "{ocr_text}" (dist={dist}) in {rule.name} at {area}'
                )
                return rule, area
            logger.warning(
                f'[Invite] ambiguous fuzzy matches for "{name}": {[item[1] for item in best_matches]}, skip'
            )

        return None, None

    @staticmethod
    def _random_point_in_area(area: tuple[int, int, int, int]) -> tuple[int, int]:
        x, y, w, h = area
        w = max(1, int(w))
        h = max(1, int(h))
        if w == 1:
            click_x = x
        else:
            click_x = int(np.random.randint(x, x + w))
        if h == 1:
            click_y = y
        else:
            click_y = int(np.random.randint(y, y + h))
        return click_x, click_y

    def _wait_selected_appear(self, pre_cnt: int, timeout: float = 5.0) -> bool:
        """
        点击后等待选中动画结束。要求连续两帧都识别到选中，避免单帧滞后误判。
        息屏下虚拟屏帧推进较慢，将等待窗口放宽至 5s 防止超时后重复点击把已选好友取消勾选。
        """
        timer = Timer(timeout).start()
        selected_count = 0
        while not timer.reached():
            self.screenshot()
            if len(self.I_SELECTED.match_all_any(self.device.image, frame_id=self.device.image_frame_id)) >= pre_cnt + 1:
                selected_count += 1
                if selected_count >= 2:
                    return True
            else:
                selected_count = 0
        return False

    def _detect_select(self, name: str = None) -> bool:
        """
        在当前的页面检测是否有好友， 如果有就选中这个好友
        :return: 是否成功选中好友
        """
        if not name:
            return False
        max_retry = 3
        self.screenshot()
        pre_cnt = len(self.I_SELECTED.match_all_any(self.device.image, frame_id=self.device.image_frame_id))
        for attempt in range(max_retry):
            self.screenshot()
            cur_cnt = len(self.I_SELECTED.match_all_any(self.device.image, frame_id=self.device.image_frame_id))
            if cur_cnt >= pre_cnt + 1:
                logger.info(f'[Invite] friend "{name}" already selected (cur_cnt={cur_cnt}, pre_cnt={pre_cnt})')
                return True
            rule, select_area = self._find_friend_area_on_page(name)
            if select_area is None:
                logger.info(f'[Invite] current page no match friend "{name}"')
                return False
            click_x, click_y = self._random_point_in_area(select_area)
            logger.info(f'[Invite] click friend "{name}" attempt {attempt + 1}/{max_retry} at ({click_x}, {click_y}), pre_cnt={pre_cnt}')
            self.device.click(x=click_x, y=click_y, control_name=rule.name)
            if self._wait_selected_appear(pre_cnt):
                logger.info(f'[Invite] friend "{name}" selected confirmed')
                return True
            # 息屏慢帧下若刚好第 1 帧已出现选中图标，避免立刻再次点击将其取消勾选
            self.screenshot()
            if len(self.I_SELECTED.match_all_any(self.device.image, frame_id=self.device.image_frame_id)) >= pre_cnt + 1:
                logger.info(f'[Invite] friend "{name}" selected detected on post-timeout frame')
                return True
        logger.warning(f'Find friend "{name}" but failed to select')
        return False

    def _get_invite_friend_list(self, config: InviteConfig) -> list[str]:
        """
        获取邀请名单。
        :param config: 邀请配置
        :return: 由配置拆分得到的好友名称列表
        """
        return config.friend_list.split('\n')

    def _open_invite_panel_if_needed(self, open_invite: bool) -> bool:
        """
        按需打开邀请面板。
        :param open_invite: 是否需要在当前流程中主动打开邀请面板
        :return: True 表示已打开邀请面板可继续选人，False 表示未能打开面板
        """
        if not open_invite:
            return True
        logger.info('Click add to invite friend')
        no_click_timeout = Timer(10).start()
        click_timer = Timer(1)
        any_clicked = False
        while True:
            self.screenshot()
            if no_click_timeout.started() and no_click_timeout.reached():
                logger.warning(
                    f'[Invite] Cannot open invite panel within 10s '
                    f'(clicked_add={any_clicked}, in_room={self.is_in_room(False)}, '
                    f'add1={self.appear(self.I_ADD_1)}, add2={self.appear(self.I_ADD_2)})'
                )
                return False
            if self.appear(self.I_LOAD_FRIEND) or self.appear(self.I_INVITE_ENSURE):
                # 面板可能仍在加载好友列表，等转圈消失再继续
                sleep(0.5)
                self.wait_until_disappear(self.I_I_LOAD, timeout=5)
                logger.info('[Invite] invite panel opened')
                return True
            if not click_timer.started() or click_timer.reached():
                clicked = self.appear_then_click(self.I_ADD_1) or \
                    self.appear_then_click(self.I_ADD_2) or \
                    self.appear_then_click(self.I_ADD_5_4) or \
                    self.appear_then_click(self.I_ADD_SEA)
                click_timer.reset()
                if clicked:
                    any_clicked = True
                    no_click_timeout.reset()

    @staticmethod
    def _normalize_friend_class_name(friend_class: str) -> str:
        """
        归一化好友分类文字，消除 OCR 近形字干扰。
        :param friend_class: OCR 识别到的分类文本
        :return: 归一化后的分类文本
        """
        mapping = {'蔡友': '寮友', '路区': '跨区', '察友': '寮友', '区': '跨区'}
        return mapping.get(friend_class, friend_class)

    def _read_friend_classes(self) -> list[str]:
        """
        识别当前可用的好友分类页签。
        :return: 分类列表，顺序与页签顺序一致
        """
        raw_list = []
        friend_class = []
        # 面板刚打开/息屏慢帧动画中 OCR 可能读空或残缺，最多重试 5 次
        for attempt in range(5):
            raw_list = [
                self.O_F_LIST_1.ocr(self.device.image).replace(' ', '').replace('、', ''),
                self.O_F_LIST_2.ocr(self.device.image).replace(' ', '').replace('、', ''),
                self.O_F_LIST_3.ocr(self.device.image).replace(' ', '').replace('、', ''),
                self.O_F_LIST_4.ocr(self.device.image).replace(' ', '').replace('、', '')
            ]
            friend_class = []
            for item in raw_list:
                if item is not None and item != '' and item in self.friend_class:
                    friend_class.append(self._normalize_friend_class_name(item))
            if friend_class:
                break
            if attempt < 4:
                logger.info(f'[Invite] Friend class OCR empty (attempt {attempt + 1}/5, raw={raw_list}), retry')
                sleep(0.5)
                self.screenshot()
        logger.info(f'Friend class: {friend_class}')
        return friend_class

    def _switch_friend_class(self, index: int) -> None:
        """
        切换到指定索引的好友分类标签（有界超时，避免息屏慢帧漏识小图标导致 60s 卡死）。
        :param index: 分类索引，0~3
        :return:
        """
        pairs = {
            0: (self.I_FLAG_1_OFF, self.I_FLAG_1_ON),
            1: (self.I_FLAG_2_OFF, self.I_FLAG_2_ON),
            2: (self.I_FLAG_3_OFF, self.I_FLAG_3_ON),
            3: (self.I_FLAG_4_OFF, self.I_FLAG_4_ON),
        }
        pair = pairs.get(index)
        if pair is None:
            return
        off_rule, on_rule = pair
        ok = self.ui_click_until_appear_or_timeout(off_rule, on_rule, interval=1.2, timeout=10)
        if not ok:
            logger.warning(f'[Invite] switch friend class index={index} timeout (10s), continue with current tab')

    def _select_current_page_friends(self, friend_list: list[str], selected_set: set[str]) -> None:
        """
        在当前分类页中尝试选择多个好友。
        :param friend_list: 目标好友名称列表
        :param selected_set: 已成功选中的好友集合（原地更新）
        :return:
        """
        for name in friend_list:
            if name not in selected_set and self._detect_select(name):
                selected_set.add(name)

    def _select_recent_mode_friends(self, friend_class: list[str], friend_list: list[str], selected_set: set[str]) -> bool:
        """
        在“最近”分类下执行好友选择。
        :param friend_class: 当前可用分类列表
        :param friend_list: 目标好友名称列表
        :param selected_set: 已成功选中的好友集合（原地更新）
        :return: True 表示流程可继续，False 表示失败
        """
        logger.info('Find recent friend')
        if '最近' not in friend_class:
            logger.warning('No recent friend')
            return False
        recent_index = friend_class.index('最近')
        self._switch_friend_class(recent_index)
        sleep(0.5)
        self.wait_until_disappear(self.I_I_LOAD, timeout=5)
        logger.info('Now find friend in ”最近“')
        self._select_current_page_friends(friend_list, selected_set)
        return True

    def _select_auto_mode_friends(self, friend_class: list[str], friend_list: list[str], selected_set: set[str]) -> None:
        """
        自动遍历所有分类并尝试选择目标好友。
        优先访问上次成功命中目标好友的分类页签（如跨区），减少无效扫描耗时。
        :param friend_class: 当前可用分类列表
        :param friend_list: 目标好友名称列表
        :param selected_set: 已成功选中的好友集合（原地更新）
        :return:
        """
        class_cache = getattr(self, '_last_friend_class_map', None)
        if class_cache is None:
            class_cache = {}
            self._last_friend_class_map = class_cache

        preferred_indices = []
        for name in friend_list:
            if name in selected_set:
                continue
            cached_cls = class_cache.get(name)
            if cached_cls and cached_cls in friend_class:
                idx = friend_class.index(cached_cls)
                if idx not in preferred_indices:
                    preferred_indices.append(idx)
        ordered_indices = preferred_indices + [i for i in range(len(friend_class)) if i not in preferred_indices]

        for index in ordered_indices:
            if len(selected_set) == len(friend_list):
                break
            self._switch_friend_class(index)
            sleep(0.5)
            self.wait_until_disappear(self.I_I_LOAD, timeout=5)
            current_class = friend_class[index]
            logger.info(f'Now find friend in {current_class}')
            before_selected = set(selected_set)
            self._select_current_page_friends(friend_list, selected_set)
            for newly_selected in selected_set - before_selected:
                class_cache[newly_selected] = current_class

    def _confirm_invite_and_validate(self, selected_set: set[str], friend_list: list[str], confirm_rule: RuleImage = None) -> bool:
        """
        点击邀请确认并校验最终结果。
        :param selected_set: 已成功选中的好友集合
        :param friend_list: 目标好友名称列表
        :return: 全部选中返回 True，否则 False
        """
        logger.info(f'[Invite] Click invite ensure (selected={sorted(selected_set)}, target={friend_list})')
        if not confirm_rule:
            confirm_rule = self.I_INVITE_ENSURE
        if not self.appear(confirm_rule):
            logger.warning('No appear invite ensure while invite friend')
        else:
            self.ui_click_until_disappear(confirm_rule, interval=1, timeout=10, confirm_frames=2)
        if len(selected_set) != len(friend_list):
            logger.warning(f'Cannot find friend (selected={sorted(selected_set)}, target={friend_list})')
            return False
        return True

    def invite_again(self, default_invite: bool=True) -> bool:
        """
        作为队长战斗胜利后再次邀请队友，
        :param default_invite:  是否勾选默认
        :return:
        """
        logger.info('Invite again')
        # 判断是否进入界面
        while 1:
            self.screenshot()
            if self.appear(self.I_GI_SURE):
                break
        # 如果勾选了默认邀请
        if default_invite:
            logger.info('Click default invite')
            while 1:
                self.screenshot()
                if self.appear(self.I_I_DEFAULT):
                    break
                if self.appear_then_click(self.I_I_NO_DEFAULT, interval=1):
                    continue
        else:
            logger.info('Click no default invite')
            while 1:
                self.screenshot()
                if self.appear(self.I_I_NO_DEFAULT):
                    break
                if self.appear_then_click(self.I_I_DEFAULT, interval=1):
                    continue

        # 点击确认
        logger.info('Click invite ensure')
        while 1:
            self.screenshot()
            if not self.appear(self.I_GI_SURE):
                break
            if self.appear_then_click(self.I_GI_SURE):
                continue

    def check_and_invite(self, default_invite: bool=True) -> bool:
        """
        队长战斗后 邀请队友
        :param default_invite:
        :return:
        """
        if not self.appear(self.I_GI_SURE):
            return False

        logger.info(f'[Invite] check_and_invite popup detected (default_invite={default_invite})')
        if default_invite:
            # 有可能是挑战失败的
            if self.appear(self.I_I_DEFAULT) or self.appear(self.I_I_NO_DEFAULT):
                logger.info('Click default invite')
                default_timer = Timer(12).start()
                while 1:
                    self.screenshot()
                    if self.is_in_room(False):
                        break
                    if not self.appear(self.I_GI_SURE):
                        logger.info('[Invite] check_and_invite popup disappeared while checking default')
                        break
                    if self.appear(self.I_I_DEFAULT):
                        break
                    if default_timer.reached():
                        logger.warning('[Invite] check_and_invite default checkbox timeout (12s), continue to confirm')
                        break
                    if self.appear_then_click(self.I_I_NO_DEFAULT, interval=1):
                        continue
        # 点击确认
        sure_timer = Timer(12).start()
        while 1:
            self.screenshot()
            if self.is_in_room(False):
                logger.info('[Invite] check_and_invite confirmed -> in room')
                break
            if not self.appear(self.I_GI_SURE):
                logger.info('[Invite] check_and_invite confirmed -> popup closed')
                break
            if sure_timer.reached():
                logger.warning('[Invite] check_and_invite confirm timeout (12s)')
                break
            if self.appear_then_click(self.I_GI_SURE, interval=1):
                continue

        return True

    def check_then_accept(self) -> bool:
        """
        队员接受邀请（增加有界超时与邀请消失兜底，避免息屏慢帧下无界空转触发 60s 卡死）
        :return: 成功进入房间返回 True，否则返回 False（交回外层继续等待）
        """
        if not self.appear_accept():
            return False
        logger.info('[Invite] Member accept icon detected, start check_then_accept')
        accept_timer = Timer(15).start()
        missing_timer = Timer(5)
        while True:
            self.screenshot()
            if self.is_in_room(False):
                logger.info('[Invite] Member accepted invitation and entered room')
                return True
            # 被秒开
            # https://github.com/runhey/OnmyojiAutoScript/issues/230
            if self.appear(GeneralBattleAssets.I_EXIT):
                logger.info('[Invite] Member entered battle directly while accepting invitation')
                return False
            if accept_timer.reached():
                logger.warning('[Invite] Member check_then_accept timeout (15s), return to wait loop')
                return False

            acted = False
            if self.appear_then_click(self.I_I_NO_DEFAULT, interval=1):
                acted = True
            elif self.appear_then_click(self.I_GI_SURE, interval=1):
                acted = True
            elif self.appear_then_click(self.I_I_ACCEPT_DEFAULT, interval=1):
                acted = True
            elif self.appear_then_click(self.I_I_ACCEPT, interval=1) or \
                    self.appear_then_click(self.I_I_ACCEPT_APPRENTICE, interval=1):
                acted = True

            if acted:
                missing_timer.clear()
                continue

            has_ui = (
                self.appear(self.I_I_NO_DEFAULT)
                or self.appear(self.I_GI_SURE)
                or self.appear(self.I_I_ACCEPT_DEFAULT)
                or self.appear(self.I_I_ACCEPT)
                or self.appear(self.I_I_ACCEPT_APPRENTICE)
            )
            if has_ui:
                missing_timer.clear()
            else:
                if not missing_timer.started():
                    missing_timer.start()
                elif missing_timer.reached():
                    logger.warning('[Invite] Member invitation UI disappeared without entering room (5s), return to wait loop')
                    return False

    def appear_accept(self) -> bool:
        """出现邀请标志"""
        return self.appear(self.I_I_ACCEPT) or self.appear(self.I_I_ACCEPT_APPRENTICE)

    def wait_battle(self, wait_time: time) -> bool:
        """
        在房间等待,(要求保证在房间里面) 队长开启战斗
        如果队长跑路了，或者的等待了很久还没开始
        :return: 如果成功进入战斗（反正就是不在房间 ）返回 True
                 如果失败了，（退出房间）返回 False
        """
        self.timer_emoji = Timer(15)
        self.timer_emoji.start()
        wait_second = wait_time.second + wait_time.minute * 60
        self.timer_wait = Timer(wait_second)
        self.timer_wait.start()
        logger.info(f'Wait battle {wait_second} seconds')
        success = True
        while 1:
            self.screenshot()

            # 如果自己在探索界面或者是庭院，那就是房间已经被销毁了
            # 两帧确认避免加载过渡页误匹配
            if self.appear(GameUiAssets.I_CHECK_MAIN) or self.appear(GameUiAssets.I_CHECK_EXPLORATION):
                self.screenshot()
                if self.appear(GameUiAssets.I_CHECK_MAIN) or self.appear(GameUiAssets.I_CHECK_EXPLORATION):
                    logger.warning('Room destroyed')
                    success = False
                    break

            if self.timer_wait.reached():
                logger.warning('Wait battle time out')
                success = False
                break

            # 如果队长跑路了，自己变成了队长: 自己也要跑路
            if self.appear(self.I_FIRE) or self.appear(self.I_FIRE_SEA):
                logger.warning('Leader run away while wait battle and become leader now')
                success = False
                break

            # 判断是否进入战斗
            if self.is_in_room(is_screenshot=False):
                if self.timer_emoji.reached():
                    self.timer_emoji.reset()
                    self.appear_then_click(self.I_GI_EMOJI_1)
                    self.appear_then_click(self.I_GI_EMOJI_2)
            else:
                break

        # 调出循环只有这些可能性：
        # 1. 进入战斗（ui是战斗）
        # 2. 队长跑路（自己还是在房间里面）
        # 3. 等待时间到没有开始（还是在房间里面）
        # 4. 房间的时间到了被迫提出房间（这个时候来到了探索界面）
        if not success:
            logger.info('Leave room')
            self.exit_room()

        return success
