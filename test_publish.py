"""python3 test_publish.py：發文時段判斷。時間都是 UTC。"""
import datetime, os
os.environ.setdefault("IG_TOKEN", "test")
from publish import slot_wait

T = lambda s: datetime.datetime.fromisoformat(s + "+00:00")
H = 3600
OLD = [T("2026-12-12T22:19:58")]  # post-19a 實際發出時間

assert slot_wait(T("2026-12-16T01:19:27"), OLD) < 0           # 12-15 那次：拖到週三，要補發不能當掉
assert slot_wait(T("2026-12-20T00:30:00"), OLD) < 0           # 週六的拖到週日
assert slot_wait(T("2026-12-19T15:00:00"), OLD) == -2 * H     # 同一天晚了，立刻發
assert slot_wait(T("2026-12-19T09:17:00"), OLD) == 3 * H + 43 * 60  # 準時觸發，等到 13:00
assert slot_wait(T("2026-12-19T06:17:00"), OLD) > 5.5 * H     # 太早，交給下一個排程
SENT = OLD + [T("2026-12-19T13:01:00")]
assert slot_wait(T("2026-12-19T13:05:00"), SENT) is None      # 同時段第二個排程不重複發
assert slot_wait(T("2026-12-20T03:00:00"), SENT) is None      # 第二個排程拖到 12 小時後也不重複發
assert slot_wait(T("2026-12-22T08:17:00"), SENT) > 0          # 下個時段照常發
assert slot_wait(T("2026-12-22T12:30:00"), OLD + [T("2026-12-20T00:31:00")]) < 0  # 上次晚發不影響下次
assert slot_wait(T("2026-12-22T16:00:00"), OLD + [T("2026-12-22T02:00:00")]) is None  # 當天早上手動發過
print("ok")
