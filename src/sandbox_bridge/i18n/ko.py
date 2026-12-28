"""Korean UI strings.

Keep this dict's key set identical to en.py -- tests/test_i18n.py enforces
that both language modules define exactly the same keys.
"""

STRINGS = {
    "app.title": "RoastLink",

    "status.disconnected": "연결 안 됨",
    "status.scanning": "기기 검색 중...",
    "status.connecting": "연결 중...",
    "status.connected": "연결됨",
    "status.error": "오류 발생",

    "status.et_label": "환경 온도 (ET)",
    "status.bt_label": "원두 온도 (BT)",
    "status.server_label": "Artisan 서버",
    "status.server_running": "실행 중 (포트 {port})",
    "status.server_stopped": "중지됨",

    "device.scan_button": "기기 검색",
    "device.connect_button": "연결",
    "device.disconnect_button": "연결 해제",
    "device.empty_list": "검색된 기기가 없습니다",
    "device.scan_failed": "기기 검색에 실패했습니다. 블루투스가 켜져 있는지 확인하세요.",

    "settings.title": "환경설정",
    "settings.language_label": "언어",
    "settings.theme_label": "테마",
    "settings.theme_light": "라이트",
    "settings.theme_dark": "다크",
    "settings.autoconnect_label": "자동 연결 사용",
    "settings.autoconnect_help": (
        "이 기능을 켜면 프로그램이 실행될 때 지난번 연결했던 샌드박스 로스터기를 "
        "자동으로 검색하여 연결합니다. 매번 [기기 검색] 버튼을 누르는 번거로움을 줄여줍니다."
    ),
    "settings.guide_open_button": "Artisan 설정 가이드 열기",
    "settings.feedback_link": "의견·버그 제보 / 업데이트 현황 ↗",
    "settings.preheat_target_label": "예열 목표온도 (°C)",
    "settings.cooling_auto_stop_label": "쿨링 자동정지 온도 (°C)",
    "settings.preheat_pre_alert_label": "예열 완료 전 알림 (°C)",
    "settings.preheat_pre_alert_helper": "{temp}°C에 알림을 통해 알려드립니다.",
    "settings.preheat_pre_alert_off": "알림 꺼짐",

    "status.emergency_stop_button": "긴급 정지",
    "status.stop_cooling_button": "쿨링 정지",

    "notice.preheat_target_reached": (
        "예열 목표({target}°C)에 도달했습니다 — 원두를 투입하고 CHARGE를 눌러주세요."
    ),
    "notice.preheat_pre_alert": (
        "예열 목표까지 약 {n}°C 남았습니다({temp}°C) — 원두 투입을 준비하세요."
    ),
    "notice.cooling_complete": "쿨링이 완료되어 자동으로 정지했습니다.",

    "error.ble_disconnected": "로스터기와의 연결이 끊어졌습니다.",
    "error.ble_reconnecting": (
        "⚠ 로스터기와의 연결이 예기치 않게 끊어졌습니다. {target}초 동안 자동으로 "
        "재연결을 시도합니다. 로스터기 전원과 거리를 확인해 주세요."
    ),
    "error.ble_reconnect_failed": (
        "자동 재연결에 실패하여 현재 Artisan과 브리지로는 로스터기를 제어할 수 "
        "없는 상태입니다. 이는 브리지 프로그램이 아니라 로스터기 자체의 블루투스 "
        "문제일 가능성이 큽니다 — 로스터기 전원을 직접 꺼서 안전하게 정지하세요."
    ),
    "error.ws_port_in_use": (
        "웹소켓 포트 {port}번이 이미 다른 프로그램에서 사용 중입니다. "
        "다른 포트를 사용하거나 충돌하는 프로그램을 종료하세요."
    ),
    "error.bluetooth_unavailable": (
        "블루투스를 사용할 수 없습니다. 블루투스가 꺼져 있거나 "
        "이 앱에 블루투스 권한이 없는지 확인하세요."
    ),
    "error.overheat_emergency": (
        "온도가 250°C 이상으로 감지되어 비상 정지했습니다. "
        "로스터기를 즉시 확인하세요 (정지 → 냉각 명령을 전송했습니다)."
    ),
    "error.artisan_lost_safety_cooling": (
        "로스팅 중 Artisan과의 연결이 30초 이상 끊겨 안전을 위해 "
        "자동으로 정지 → 냉각 명령을 전송했습니다."
    ),
    "error.emergency_stop_activated": (
        "긴급 정지가 실행되었습니다. 예열을 취소하고 정지 → 냉각 명령을 전송했습니다."
    ),
    "error.preheat_timeout": (
        "예열이 제한 시간 내에 목표 온도({target}°C)에 도달하지 못해 예열을 중단했습니다."
    ),

    # M-notice-popup (2026-09-01): actual pop-up windows for safety-relevant
    # alerts (see ui/notice_popup.py) -- these are meant to be noticed even
    # when the user isn't looking at this window.
    "popup.ok_button": "확인",
    "popup.cooling_started_title": "냉각 시작",
    "popup.cooling_started_body": (
        "냉각이 시작되었습니다. 10초 안에 팬 소리가 커지지 않는다면, 먼저 이 "
        "프로그램에서 \"쿨링 정지\"를 누르신 후 Artisan 화면에서 끄기 → 시작 → "
        "배출을 3초 간격으로 천천히 눌러 보세요."
    ),
    "popup.connection_issue_title": "연결 확인 필요",
    "popup.connection_issue_body": "연결이 끊어졌습니다. 블루투스 상태를 확인하세요.",
    "popup.reconnecting_title": "연결 끊김 - 재연결 시도 중",
    "popup.reconnected_title": "재연결됨",
    "popup.reconnected_body": "재연결되었습니다.",
    "popup.ble_reconnect_failed_title": "재연결 실패",

    "guide.window_title": "Artisan 연동 설정 가이드",
    "guide.intro": (
        "아래 단계를 Artisan에서 순서대로 설정하면 이 브리지와 정상적으로 연동됩니다. "
        "각 명령 상자 옆의 [복사] 버튼을 누르면 해당 문자열이 클립보드에 복사되며, "
        "Artisan의 해당 입력란에 그대로 붙여넣으면 됩니다."
    ),
    "guide.copy_button": "복사",
    "guide.copied_button": "복사됨!",

    "guide.step1_title": "1단계 — 장비 설정 (Config > Device)",
    "guide.step1_body": (
        "Meter(센서 종류)를 'WebSocket'으로 설정하고, Curves/LCDs에서 "
        "ET(환경 온도)와 BT(원두 온도)를 모두 체크하세요."
    ),

    "guide.step2_title": "2단계 — 포트 설정 (Config > Port > WebSocket 탭)",
    "guide.step2_body": (
        "반드시 'Network' 탭이 아닌 'WebSocket' 탭에서 설정하세요. Host는 "
        "'localhost', Port는 이 브리지 화면에 표시된 포트 번호(현재: {port})를 "
        "입력하세요. Data Request는 'getData', Input1 Node는 'BT', "
        "Input2 Node는 'ET', Mode는 'C'(섭씨)로 설정하세요."
    ),
    "guide.step2_data_request_label": "Data Request 값",
    "guide.notice_websocket_nodes": (
        "⚠ 중요: Artisan의 '시리얼 포트 설정 > 웹소켓' 탭에서 입력(Input) 1의 "
        "마디(Node)는 반드시 'BT', 입력 2의 마디는 'ET', 모드(Mode)는 'C'로 "
        "설정하세요. 이 값들이 비어 있으면 온도가 화면에 전혀 표시되지 않습니다."
    ),

    "guide.step3_title": "3단계 — 샘플링 (Config > Sampling)",
    "guide.step3_body": (
        "샘플링 주기를 2.0초로 설정하고 'Keep ON'을 체크한 뒤 확인을 누르세요. "
        "이 창에는 보통 WebSocket Command 입력칸이 따로 없습니다(실기 확인됨) — "
        "있다면 아래 명령을 붙여넣어도 되지만, 없어도 상관없습니다. 브리지가 "
        "이 명령 없이도 자체적으로 온도를 주기적으로 갱신하므로, 이 칸이 안 "
        "보이면 그냥 4단계로 넘어가셔도 됩니다."
    ),
    "guide.step3_command_label": "샘플링 명령 (HPTEMP)",

    "guide.step4_title": "4단계 — 이벤트 버튼 (Config > Events > Config)",
    "guide.step4_body": (
        "아래 5개 버튼 각각의 WebSocket Command 필드에 대응하는 명령을 붙여넣으세요. "
        "여기 적힌 명령은 로스터기 와이어 명령이 아니라 브리지가 이해하는 안전 토큰입니다 "
        "— 브리지가 이 토큰을 받아 내부적으로 안전한 순서(정지 → 냉각 등)로 변환해 "
        "로스터기에 전달합니다."
    ),
    "guide.event_start_label": "START (예열 시작)",
    "guide.event_charge_label": "CHARGE (로스팅 시작, 투입)",
    "guide.event_drop_label": "DROP (배출/정지)",
    "guide.event_off_label": "OFF (꺼짐)",
    "guide.event_cool_end_label": "COOL END (냉각 종료)",

    "guide.step5_title": "5단계 — 슬라이더 (Config > Events > Sliders)",
    "guide.step5_body": (
        "커스텀 슬라이더는 이중 중괄호({{ }}) 이스케이프가 필수이며, 명령 안의 "
        "홑겹 중괄호({})는 Artisan이 실제 슬라이더 값으로 치환하는 자리입니다. "
        "아래 문자열을 그대로 붙여넣으세요(중괄호 개수를 변경하지 마세요)."
    ),
    "guide.slider_air_label": "Air (공기/팬)",
    "guide.slider_drum_label": "Drum (드럼)",
    "guide.slider_burner_label": "Burner (화력)",

    "guide.step6_title": "6단계 — 온도 단위 (Config > Temperature)",
    "guide.step6_body": "Celsius Mode(섭씨)로 설정하세요.",

    "guide.notice_message_history": (
        "⚠ 참고: '메세지 히스토리(Message History)' 설정의 투입(startRoasting)/"
        "배출(endRoasting) 필드는 비워두세요. 채워져 있어도 동작에 문제는 없지만, "
        "혼란을 막기 위해 비워두는 것을 권장합니다."
    ),

    "guide.followup_note": (
        "참고: Artisan 설정 파일(.aset)을 자동으로 불러오는 프리셋 기능은 아직 "
        "제공되지 않습니다(후속 과제). 지금은 위 단계를 따라 직접 설정해 주세요."
    ),
}
