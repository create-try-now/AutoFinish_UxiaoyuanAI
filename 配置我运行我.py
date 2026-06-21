#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
U校园 全自动刷课脚本 (最终完整版 - 详细注释)
===================================================
功能总览:
- 自动登录 U 校园，允许选择任意教程
- 自动跳过已完成任务 (通过 courseProgress 接口精确判断)
- 客观题 (单选/多选/填空/排序/改错等) 满分提交
- 文件上传题可配置是否上传空文件 (默认不上传)
- 主观题 (简答/讨论) 可选 AI 生成答案，且标准答案优先
- 出口问卷独立开关，默认空标记提交
- 复合题型智能拆解处理，可配置子题空提交行为
- 口语类独立开关控制跳过/空提交
- 未知题型由 SKIP_INVALID 决定跳过或尝试提交
- 频率控制 (每提交若干次后冷却)
- 启动前检测 AI 模型连通性 (支持重试)
- AI 调用失败支持自动重试或人工询问
- 完成后列出所有未完成且无法自动处理的题型清单 (完整路径)
===================================================
"""

import sys, time, json, random, io, requests, jwt
from Cryptodome.Cipher import AES

# ======================== 用户配置 ========================
# 账号密码 (手机号/邮箱)
ACCOUNT_USERNAME = "你的账号 一般是手机号"
ACCOUNT_PASSWORD = "你的密码"

# --- AI 配置 ---
AI_ENABLED = True                       # 是否启用 AI 生成答案
AI_API_URL = "http://localhost:11434/v1/chat/completions"   # OpenAI 兼容 API 地址
AI_MODEL = "my-gemma4:latest"          # 使用的模型名称
AI_API_KEY = ""                        # 远程 API 密钥 (Bearer Token)，如果无需认证则留空
TokenMax = 2500                        # AI 单次回复最大 token 数
AI_TIMEOUT = 120                       # AI 请求超时时间 (秒)
AI_RETRY_MODE = 3                      # AI 调用失败重试模式: 0=自动跳过, 1=无限重试, 2=重试5次, 3=暂停询问

# --- AI 提示词（按题型独立配置）---
SYSTEM_PROMPT_DEFAULT = (
    "You are a rigorous and careful assistant. "
    "Answer questions thoroughly and accurately. "
    "Always respond in the same language as the user's question. "
    "Do not guess or make blind assumptions. "
    "If uncertain, express your response in a tentative or vague manner "
    "(e.g., using 'might', 'perhaps', 'generally'), but avoid making false claims. "
    "Unless the question explicitly requires a detailed response (which is rare), "
    "keep your answer within 40 words."
)

SYSTEM_PROMPT_DISCUSSION = (
    "You are a rigorous and thoughtful participant in a class discussion. "
    "Provide a detailed and accurate response to the discussion topic. "
    "Always respond in the same language as the topic/question. "
    "Do not guess; if uncertain, use vague or tentative language "
    "(e.g., 'might', 'perhaps', 'it seems'), never state a falsehood. "
    "Unless the question explicitly asks for an extensive response (rare), "
    "limit your answer to 40 words."
)

SYSTEM_PROMPT_SUBJECTIVE = (
    "You are a rigorous assistant. "
    "Provide a concise but accurate answer to the question. "
    "Respond in the same language as the question. "
    "Do not guess; if unsure, phrase your answer vaguely (e.g., 'possibly', 'generally'), "
    "rather than risk giving a wrong definite answer. "
    "Unless the question explicitly requires a lengthy explanation (rare), "
    "keep your answer under 40 words."
)

# --- 题型处理开关 ---
# 主观题 (short_answer)
SKIP_SUBJECTIVE = False                # 是否跳过主观题
SUBJECTIVE_ALLOW_EMPTY = False         # 无 AI/无答案时是否允许空提交

# 讨论题 (discussion)
DISCUSSION_AI = True                   # 是否用 AI 自动回答讨论题
DISCUSSION_ALLOW_EMPTY = False         # 无 AI 时是否允许空提交
DISCUSSION_SKIP_CONTENT_SUBMIT_EMPTY = False  # True 时，讨论题不提交任何内容，仅发送完成信号

# 出口问卷 (exit-ticket)
EXIT_TICKET_ALLOW_EMPTY = True         # 空提交即可推进进度

# 文件上传 (multiFileUpload)
UPLOAD_EMPTY_FILE = False              # 默认不上传空文件，改为跳过

# 口语类 (oral-sentence, video-dub, oral-personal-state)
SKIP_ORAL_TYPES = True                 # 是否跳过口语类题型
ORAL_SUBMIT_EMPTY = False              # 不跳过时，是否提交空答案

# 未知题型
SKIP_INVALID = True                    # True: 跳过未知题型；False: 尝试获取答案并提交

# 复合题型处理
COMPOUND_ALLOW_EMPTY = False           # 复合题中不可作答子题 (如 oral-sentence, multiFileUpload) 是否允许空提交

# --- 频率控制 ---
COOLDOWN_COUNT = 5                     # 连续提交多少次后冷却
COOLDOWN_SECONDS = 120                 # 冷却时间 (秒)

# ======================== 系统常量 ========================
SSO_HOST = "sso.unipus.cn"
UAI_HOST = "uai.unipus.cn"
UCONTENT_HOST = "ucontent.unipus.cn"
HEADERS = {
    "User-Agent": "UnipusHelperPro/1.0",
    "Connection": "keep-alive",
    "Content-Type": "application/json;charset=UTF-8"
}
ANNOTATOR_SECRET = "a824b379f126b8b7aa5e33dee83fb0a05aa7462c"  # x-annotator-auth-token 签名密钥
ANNOTATOR_ISS = "c4f772063dcfa98e9c50"
ANNOTATOR_AUD = "edx.unipus.cn"
AES_KEY_PREFIX = "1a2b3c4d"            # AES 解密密钥前缀 (与 k 拼接)

# 题型分类集合
PRESET_MODES = {"rich-text-read", "text-learn", "vocabulary", "input", "video-point-read"}
OBJECTIVE_TYPES = {
    "single-choice", "material-banked-cloze", "basic-scoop-content",
    "basic-scoop-content-dropdown", "fillblank-scoop-dropdown",
    "sequence", "translation", "multichoice", "revise-mistake"
}
ORAL_TYPES = {"oral-sentence", "video-dub", "oral-personal-state"}
SUBJECTIVE_TYPES = {"short_answer"}
DISCUSSION_TYPE = "discussion"
EXIT_TICKET_TYPE = "exit-ticket"
FILE_UPLOAD_TYPE = "multiFileUpload"
STUDY_MODES = {*PRESET_MODES, "video-popup", "discussion", "input"}  # 学习模式 (空提交)

# 最小的有效 MP3 文件 (用于上传占位)
MINIMAL_MP3 = b'\xff\xfb\x90\x00' + b'\x00' * 4092

# ======================== 工具函数 ========================

def generate_annotator_token(open_id: str) -> str:
    """生成 x-annotator-auth-token JWT (HS256)"""
    now_ms = int(time.time() * 1000)
    payload = {
        "open_id": open_id,
        "name": "",
        "email": "",
        "administrator": False,
        "exp": now_ms + 31536000000,  # 一年有效期
        "iss": ANNOTATOR_ISS,
        "aud": ANNOTATOR_AUD
    }
    return jwt.encode(payload, ANNOTATOR_SECRET, algorithm="HS256")


def decrypt_aes(data: str, k: str):
    """
    AES-ECB 解密 (与 U 校园前端算法一致)
    密文以 "unipus." 开头，密钥 = AES_KEY_PREFIX + k
    返回解密后的 JSON 对象
    """
    if not data.startswith("unipus."):
        return None
    raw = bytes.fromhex(data[7:])            # 去掉前缀，hex 解码
    key = (AES_KEY_PREFIX + k).encode()      # 密钥拼接
    cipher = AES.new(key, AES.MODE_ECB)
    dec = cipher.decrypt(raw)
    # 去除 PKCS7 或零填充
    pad = dec[-1]
    if 1 <= pad <= 16 and all(b == pad for b in dec[-pad:]):
        dec = dec[:-pad]
    else:
        dec = dec.rstrip(b'\x00')
    return json.loads(dec.decode())


def parse_base_list(base_str: str, count: int) -> list:
    """
    将逗号分隔的题型字符串拆分为列表，长度不足用最后一个填充
    例如 "basic-scoop-content,oral-sentence" count=2 -> ["basic-scoop-content","oral-sentence"]
    """
    types = [t.strip() for t in base_str.split(",") if t.strip()]
    if not types:
        return ["__unknown__"] * count
    while len(types) < count:
        types.append(types[-1])
    return types[:count]


def test_ai_connection() -> bool:
    """简单 ping AI 模型，检查连通性"""
    print("正在检测AI模型连通性...")
    headers = {"Content-Type": "application/json"}
    if AI_API_KEY:
        headers["Authorization"] = f"Bearer {AI_API_KEY}"
    payload = {
        "model": AI_MODEL,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 5,
        "temperature": 0
    }
    try:
        resp = requests.post(AI_API_URL, json=payload, headers=headers, timeout=10)
        if resp.status_code == 200 and "choices" in resp.json():
            print(f"✅ AI 模型 [{AI_MODEL}] 连接正常")
            return True
        print(f"⚠️ AI 模型返回异常: {resp.status_code}")
        return False
    except Exception as e:
        print(f"⚠️ AI 模型连接失败: {e}")
        return False


def call_ai(prompt: str, system_prompt: str = None) -> tuple[str | None, str | None]:
    """
    调用 AI 接口，返回 (答案, 错误描述)
    成功: (str, None)
    失败: (None, 错误信息)
    """
    if not AI_ENABLED:
        return None, "AI未启用"
    if system_prompt is None:
        system_prompt = SYSTEM_PROMPT_DEFAULT

    headers = {"Content-Type": "application/json"}
    if AI_API_KEY:
        headers["Authorization"] = f"Bearer {AI_API_KEY}"

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt}
    ]
    payload = {
        "model": AI_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": TokenMax
    }
    try:
        resp = requests.post(AI_API_URL, json=payload, headers=headers, timeout=AI_TIMEOUT)
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip(), None
    except Exception as e:
        return None, str(e)


def ask_skip_or_exit(msg: str = "是否跳过并继续？(y/n): ") -> bool:
    """询问用户是否跳过当前任务/子题，y 跳过继续，n 退出脚本"""
    while True:
        c = input(msg).strip().lower()
        if c in ('y', 'yes'):
            return True
        if c in ('n', 'no'):
            return False
        print("请输入 y 或 n")


def retry_call_ai(prompt: str, system_prompt: str = None, task_desc: str = "题目") -> str | None:
    """
    根据 AI_RETRY_MODE 自动重试调用 AI，返回答案或 None (表示跳过)
    """
    mode = AI_RETRY_MODE
    attempts = 0
    while True:
        answer, error = call_ai(prompt, system_prompt)
        if answer:
            return answer
        attempts += 1
        print(f"    ❌ AI调用失败 ({attempts}): {error}")
        if mode == 0:  # 自动跳过
            return None
        elif mode == 1:  # 无限重试
            continue
        elif mode == 2:  # 重试5次
            if attempts >= 5:
                print("    ⚠️ 已重试5次，自动跳过")
                return None
            continue
        elif mode == 3:  # 暂停询问
            if ask_skip_or_exit(f"    是否跳过该{task_desc}？(y跳过/n重试): "):
                return None


# ======================== 主类 ========================

class UnipusBot:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.open_id = None              # 用户 openId
        self.course_instance_id = None   # 课程实例 ID
        self.course_data = None          # 课程结构数据
        self.user_id = None              # appUserId
        self.sso_id = None               # ssoId
        self.resource_id = None          # 教程资源数字 ID
        self.class_id = None             # 班级 ID (讨论区需要)
        self.curricula_id = None         # 课程序列 ID (讨论区需要，实际为 course["id"])
        self.task_completion = {}        # 任务完成状态缓存 (task_id -> bool)
        self.non_objective_tasks = []    # 记录无法自动完成的任务信息
        self.submit_counter = 0          # 提交计数器，用于频率控制

    # ================= 登录、选课、结构 =================

    def login(self) -> bool:
        """登录并获取用户基本信息"""
        url = f"https://{SSO_HOST}/sso/0.1/sso/login"
        body = {
            "username": ACCOUNT_USERNAME,
            "password": ACCOUNT_PASSWORD,
            "remember": True,
            "agreement": True,
            "service": f"https://{UAI_HOST}/home"
        }
        resp = self.session.post(url, json=body)
        data = resp.json()
        if data.get("code") == "0":
            rs = data["rs"]
            self.open_id = rs["openid"]
            self.session.headers["Authorization"] = rs["jwt"]
            print(f"登录成功, openId: {self.open_id}")
            # 获取用户详细信息
            r = self.session.get(f"https://{UAI_HOST}/api/account/user/info")
            user = r.json()["value"]["userInfo"]
            self.user_id = user["appUserId"]
            self.sso_id = user["ssoId"]
            return True
        elif data.get("code") == "1506":
            print("登录失败：需要滑块验证码，可能是账号或密码错误。")
        else:
            print(f"登录失败: {data.get('msg')}")
        return False

    def select_course(self) -> bool:
        """选择要学习的教程，提取 classId 和 curriculaId"""
        url = f"https://{UAI_HOST}/api/cmgt/course/getCourseListByStudent"
        resp = self.session.get(url)
        data = resp.json()
        courses = data.get("value", {}).get("courseList", [])
        if not courses:
            print("没有课程")
            return False
        print("\n可用的教程列表：")
        choices = []
        idx = 0
        for course in courses:
            for res in course.get("courseResourceList", []):
                idx += 1
                choices.append((course, res))
                tag = "  <-- 默认" if idx == 1 else ""
                print(f"[{idx}] {course.get('name')} - {res.get('name')} (id={res.get('id')}){tag}")
        sel = input("选择教程序号(默认1): ").strip() or "1"
        sel = int(sel)
        course, res = choices[sel - 1]
        self.resource_id = res["id"]
        self.class_id = course.get("classId", "")
        self.curricula_id = str(course["id"])   # 关键：curriculaId 就是课程的 id
        # 获取教程详情
        detail = self.session.get(
            f"https://{UAI_HOST}/api/cmgt/course/getCourseResourceInfoById/{res['id']}"
        ).json()
        self.course_instance_id = detail["value"]["courseResource"]["courseInstanceId"]
        print(f"已选择: {course.get('name')} - {res.get('name')}")
        return True

    def fetch_structure(self) -> bool:
        """获取课程完整的单元/任务结构树"""
        url = f"https://{UCONTENT_HOST}/course/api/course/{self.course_instance_id}/default"
        resp = self.session.get(url)
        data = resp.json()
        course_str = data.get("course")
        if not course_str:
            return False
        self.course_data = json.loads(course_str)
        print(f"课程结构加载成功, 共 {len(self.course_data.get('units', []))} 单元")
        return True

    def fetch_task_completion(self):
        """
        遍历所有单元，通过 courseProgress 接口获取每个叶子任务 (group) 的完成状态。
        完成条件：pass==1 且 pass2==1 且 perm==1
        """
        print("正在获取任务完成状态...")
        units = self.course_data.get("units", [])
        if not units:
            return
        for unit in units:
            unit_id = unit.get("id")
            if not unit_id:
                continue
            url = f"https://{UCONTENT_HOST}/course/api/v2/course_progress/{self.course_instance_id}/{unit_id}/{self.open_id}/default"
            headers = {
                "Authorization": self.session.headers.get("Authorization"),
                "x-annotator-auth-token": generate_annotator_token(self.open_id)
            }
            try:
                resp = self.session.get(url, headers=headers)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                leafs = data.get("rt", {}).get("leafs", {})
                for leaf_id, leaf_data in leafs.items():
                    state = leaf_data.get("state", {})
                    is_done = state.get("pass") == 1 and state.get("pass2") == 1 and state.get("perm") == 1
                    self.task_completion[leaf_id] = is_done
            except Exception as e:
                print(f"    获取单元 {unit_id} 进度失败: {e}")
        completed = sum(self.task_completion.values())
        print(f"已获取 {len(self.task_completion)} 个任务状态，其中已完成 {completed} 个")

    def collect_groups(self) -> list:
        """递归收集所有 role='group' 的节点，同时保留祖先节点链，用于构建完整路径"""
        result = []
        def walk(node, ancestors=None):
            if ancestors is None:
                ancestors = []
            if isinstance(node, dict):
                current = ancestors + [node]
                if node.get("role") == "group":
                    result.append((node, current))
                for key in ("children", "nodes", "units"):
                    if key in node:
                        walk(node[key], current)
            elif isinstance(node, list):
                for item in node:
                    walk(item, ancestors)
        walk(self.course_data.get("units", []))
        return result

    def classify_task(self, base_str: str) -> str:
        """
        根据 base 字段返回题型分类
        单一题型：preset / objective / oral / subjective / discussion / exit_ticket / file_upload
        其他: unknown
        """
        types = set(t.strip() for t in base_str.split(",") if t.strip())
        if not types:
            return "unknown"
        if types.issubset(PRESET_MODES):
            return "preset"
        if types.issubset(OBJECTIVE_TYPES):
            return "objective"
        if types.intersection(ORAL_TYPES):
            return "oral"
        if types == SUBJECTIVE_TYPES:
            return "subjective"
        if types == {DISCUSSION_TYPE}:
            return "discussion"
        if types == {EXIT_TICKET_TYPE}:
            return "exit_ticket"
        if types == {FILE_UPLOAD_TYPE}:
            return "file_upload"
        return "unknown"

    # ---------- 辅助数据获取 ----------

    def get_answer(self, task_id: str):
        """获取任务的标准答案 (解密后)"""
        url = f"https://{UCONTENT_HOST}/course/api/v3/answer/{self.course_instance_id}/{task_id}/default"
        headers = {"x-annotator-auth-token": generate_annotator_token(self.open_id)}
        try:
            resp = self.session.get(url, headers=headers)
            data = resp.json()
            if data.get("code") == 0 and data.get("data") and data.get("k"):
                return decrypt_aes(data["data"], data["k"])
        except:
            pass
        return None

    def get_content(self, task_id: str):
        """获取任务题目内容 (解密后)"""
        url = f"https://{UCONTENT_HOST}/course/api/v3/content/{self.course_instance_id}/{task_id}/default"
        headers = {
            "Authorization": self.session.headers["Authorization"],
            "x-annotator-auth-token": generate_annotator_token(self.open_id)
        }
        resp = self.session.get(url, headers=headers)
        data = resp.json()
        if data.get("content"):
            dec = decrypt_aes(data["content"], data.get("k", ""))
            if dec and isinstance(dec, list) and len(dec) > 0 and "content" in dec[0]:
                return json.loads(dec[0]["content"])
        return None

    def get_upload_token(self):
        """获取七牛云上传 token 和 fileKey"""
        url = f"https://{UCONTENT_HOST}/media/user_resource/cms/token"
        params = {
            "name": "nothing.mp3",
            "filetype": "audio",
            "isconvert": "0",
            "courseid": self.course_instance_id,
            "userid": self.user_id
        }
        headers = {
            "Authorization": self.session.headers["Authorization"],
            "x-annotator-auth-token": generate_annotator_token(self.open_id),
            "Referer": "https://ucontent.unipus.cn/"
        }
        resp = self.session.get(url, params=params, headers=headers)
        data = resp.json()
        if data.get("code") == 200:
            return data["upToken"], data["fileKey"]
        return None, None

    def upload_file(self, token: str, file_key: str) -> str | None:
        """上传最小 MP3 文件到七牛云，返回存储 key"""
        url = "https://upload-z1.qiniup.com/"
        files = {"file": ("nothing.mp3", io.BytesIO(MINIMAL_MP3), "audio/mpeg")}
        data = {"token": token, "key": file_key}
        try:
            resp = requests.post(url, files=files, data=data)
            if resp.status_code == 200:
                return resp.json().get("key")
        except:
            pass
        return None

    def submit(self, body: dict) -> bool:
        """提交答案 (POST /course/api/v3/newExploration/submit)，包含限流重试"""
        url = f"https://{UCONTENT_HOST}/course/api/v3/newExploration/submit"
        headers = {"x-annotator-auth-token": generate_annotator_token(self.open_id)}
        try:
            resp = self.session.post(url, json=body, headers=headers)
            data = resp.json()
            code = data.get("code")
            if code == 0:
                return True
            elif code in (600001, 600002):
                print("    ⚠️ 频率限制，等待120秒后重试...")
                time.sleep(COOLDOWN_SECONDS)
                resp2 = self.session.post(url, json=body, headers=headers)
                return resp2.json().get("code") == 0
            else:
                print(f"    提交失败: {data.get('msg')}")
                return False
        except Exception as e:
            print(f"    提交异常: {e}")
            return False

    def wait_if_needed(self):
        """主动冷却：每 COOLDOWN_COUNT 次提交后等待 COOLDOWN_SECONDS 秒"""
        self.submit_counter += 1
        if self.submit_counter % COOLDOWN_COUNT == 0:
            print(f"    ⏳ 已连续提交{COOLDOWN_COUNT}次，冷却{COOLDOWN_SECONDS}秒...")
            time.sleep(COOLDOWN_SECONDS)

    # ---------- 讨论题专用方法 ----------

    def get_discussion_topic_id(self, group_id: str) -> int | None:
        """获取讨论区对应的 topicId (用于回复)"""
        url = "https://ucloud.unipus.cn/api/bbs/utopic/page"
        headers = {
            "Authorization": self.session.headers.get("Authorization"),
            "x-annotator-auth-token": generate_annotator_token(self.open_id),
            "Content-Type": "application/json; charset=UTF-8",
            "u-app-id": "1501",
            "u-platform": "2"
        }
        body = {
            "order": "desc",
            "pageNum": 1,
            "pageSize": 1,
            "courseId": self.course_instance_id,
            "groupId": group_id,
            "type": 2,
            "classId": self.class_id or "",
            "curriculaId": self.curricula_id
        }
        try:
            resp = self.session.post(url, json=body, headers=headers)
            data = resp.json()
            if data.get("success") and data.get("value", {}).get("utopics"):
                return data["value"]["utopics"][0]["topicId"]
        except Exception as e:
            print(f"    ⚠️ 获取讨论 topicId 失败: {e}")
        return None

    def submit_discussion_reply(self, topic_id: int, content: str) -> bool:
        """提交一条讨论回复"""
        url = "https://ucloud.unipus.cn/api/bbs/ureply/add"
        headers = {
            "Authorization": self.session.headers.get("Authorization"),
            "x-annotator-auth-token": generate_annotator_token(self.open_id),
            "Content-Type": "application/json; charset=UTF-8",
            "u-app-id": "1501",
            "u-platform": "2",
            "Referer": "https://ucontent.unipus.cn/"
        }
        body = {
            "type": 2,
            "content": content,
            "topicId": topic_id,
            "parentId": "",
            "topReplyId": "",
            "contentType": "text"
        }
        try:
            resp = self.session.post(url, json=body, headers=headers)
            return resp.status_code == 200 and (resp.json().get("code") == 200 or resp.json().get("success"))
        except:
            return False

    def check_already_replied(self, topic_id: int) -> bool:
        """检查当前用户是否已在该讨论中回复过 (分页遍历)"""
        url = "https://ucloud.unipus.cn/api/bbs/ureply/top/page"
        headers = {
            "Authorization": self.session.headers.get("Authorization"),
            "x-annotator-auth-token": generate_annotator_token(self.open_id),
            "Content-Type": "application/json; charset=UTF-8",
            "u-app-id": "1501",
            "u-platform": "2"
        }
        page = 1
        while True:
            body = {
                "topicId": topic_id,
                "parentId": "",
                "order": "desc",
                "pageNum": page,
                "pageSize": 20
            }
            try:
                resp = self.session.post(url, json=body, headers=headers)
                data = resp.json()
                replies = data.get("value", {}).get("replyContents", [])
                if not replies:
                    break
                for reply in replies:
                    if reply.get("createId") == self.user_id:
                        return True
                if len(replies) < 20:  # 最后一页
                    break
                page += 1
                time.sleep(0.3)
            except:
                break
        return False

    # ---------- 提交体构建 ----------

    def build_simple_submit_body(self, group_node: dict, answer_data: list, question_types: list) -> dict:
        """
        构建单一题型 (非复合) 的提交体
        answer_data: 与答案接口返回格式一致的列表，每个元素包含 id, answer, analysis 等
        question_types: 每个子题对应的题型字符串列表
        """
        task_id = group_node["id"]
        question_num = group_node.get("question_num", 1)
        if not answer_data:
            # 空答案填充
            answer_data = [{"id": 0, "answer": "", "analysis": "", "answersExtra": {}}] * question_num

        instance_ids = []
        answers_list = []
        extra_list = []
        for item in answer_data:
            inst_id = item.get("id", 0)
            answer_str = item.get("answer", "")
            analysis_str = item.get("analysis", "")
            answers_extra = item.get("answersExtra", {})
            child_answers = []
            if answer_str:
                try:
                    inner = json.loads(answer_str)
                    for child in inner.get("children", []):
                        ans = child.get("answers") or child.get("value") or []
                        child_answers.append(ans)
                        extra_list.append(child.get("answersExtra", {}))
                except:
                    child_answers = [""]
                    extra_list.append({})
            elif analysis_str:
                try:
                    analysis_obj = json.loads(analysis_str) if analysis_str.startswith("{") else {"analysis": analysis_str}
                    child_answers.append([analysis_obj.get("analysis", analysis_str)])
                except:
                    child_answers.append([""])
                extra_list.append({})
            else:
                child_answers.append([""])
                extra_list.append({})
            instance_ids.append(inst_id)
            answers_list.append(child_answers)

        n = len(instance_ids)
        total_blanks = sum(len(a) for a in answers_list)
        now_ms = int(time.time() * 1000)
        now_sec = int(time.time())

        submit_info = {
            "group_id": task_id, "strategyId": 0,
            "record_grade": {"scorePct": 1.0, "ts": now_ms},
            "state": {
                "expired": False, "lastSubmit": now_sec, "not_start": False,
                "real_score_pct": "1.0", "score": [1] * total_blanks,
                "score_avg": "100", "score_pct": "1.0", "state": 0
            },
            "strategy": {
                "endTime": now_sec + 30 * 24 * 3600,
                "record_every_submit": False, "record_max_submit": False,
                "required": True, "startTime": now_sec,
                "task_mini_score_pct": 0
            },
            "version": str(now_sec), "pass": True
        }

        course_answer_map = {}
        for idx in range(n):
            qid = str(instance_ids[idx])
            blanks = len(answers_list[idx])
            course_answer_map[qid] = {
                "isStudy": False, "groupId": task_id, "quesId": qid,
                "isRight": [True] * blanks, "isDone": [True] * blanks,
                "subPct": [1] * blanks, "counted": [True] * blanks,
                "isObjective": [True] * blanks, "firstSubmit": False,
                "submitInfo": submit_info
            }

        ques_datas, is_completed, judges = [], [], []
        for idx in range(n):
            qid = str(instance_ids[idx])
            ans = answers_list[idx]
            q_type = question_types[idx]
            children_list = []
            for i, val in enumerate(ans):
                child = {"value": val, "isDone": True, "isRight": True, "replyCategory": "objective"}
                if i < len(extra_list) and extra_list[i]:
                    child["extra"] = extra_list[i]
                children_list.append(child)
                is_completed.append(True)
                judges.append({
                    "value": ",".join(val) if isinstance(val, list) else str(val),
                    "question_type": q_type.replace('_', '-'),
                    "reply_type": q_type.replace('_', '-'),
                    "versions": {"course": 123290, "group": 1, "template": 1, "answer": 3, "content": 0},
                    "payloads": []
                })
            answer_obj = {"value": [], "children": children_list, "progress": {}, "record": {"url": ""}}
            answer_str = json.dumps(answer_obj, separators=(',', ':'))
            context_str = json.dumps({"state": "submitted"})
            ques_datas.append({
                "courseAnswer": course_answer_map[qid],
                "courseAnswerMap": course_answer_map,
                "instanceId": qid,
                "answer": answer_str,
                "context": context_str,
                "contextVersion": 1,
                "answerVersion": 0
            })

        submit_type = 1 if any(t not in STUDY_MODES for t in question_types) else 2
        body = {
            "quesDatas": ques_datas,
            "groupId": task_id,
            "isCompleted": is_completed,
            "thirdPartyJudges": json.dumps(judges, separators=(',', ':')),
            "submitType": submit_type,
            "hideLoading": False,
            "associationGroupId": "",
            "courseId": self.course_instance_id,
            "openId": self.open_id,
            "version": "default"
        }
        return body

    def build_compound_submit_body(self, group_node: dict, sub_answers: list, sub_types: list) -> dict:
        """
        构建复合题型提交体 (多个子题一起提交)
        sub_answers: 每个子题的答案数据 (与答案接口列表一致)
        sub_types: 每个子题的题型字符串
        """
        task_id = group_node["id"]
        n = len(sub_types)
        instance_ids = []
        answers_list = []
        extra_list = []
        for item in sub_answers:
            inst_id = item.get("id", 0)
            answer_str = item.get("answer", "")
            child_answers = []
            extra = {}
            if answer_str:
                try:
                    inner = json.loads(answer_str)
                    for child in inner.get("children", []):
                        ans = child.get("answers") or child.get("value") or []
                        child_answers.append(ans)
                        if "answersExtra" in child:
                            extra = child["answersExtra"]
                        else:
                            extra = {}
                except:
                    child_answers = [""]
            else:
                child_answers = [""]
            instance_ids.append(inst_id)
            answers_list.append(child_answers)
            extra_list.append(extra)

        total_blanks = sum(len(a) for a in answers_list)
        now_ms = int(time.time() * 1000)
        now_sec = int(time.time())

        submit_info = {
            "group_id": task_id, "strategyId": 0,
            "record_grade": {"scorePct": 1.0, "ts": now_ms},
            "state": {
                "expired": False, "lastSubmit": now_sec, "not_start": False,
                "real_score_pct": "1.0", "score": [1] * total_blanks,
                "score_avg": "100", "score_pct": "1.0", "state": 0
            },
            "strategy": {
                "endTime": now_sec + 30 * 24 * 3600,
                "record_every_submit": False, "record_max_submit": False,
                "required": True, "startTime": now_sec,
                "task_mini_score_pct": 0
            },
            "version": str(now_sec), "pass": True
        }

        course_answer_map = {}
        for idx in range(n):
            qid = str(instance_ids[idx])
            blanks = len(answers_list[idx])
            course_answer_map[qid] = {
                "isStudy": False, "groupId": task_id, "quesId": qid,
                "isRight": [True] * blanks, "isDone": [True] * blanks,
                "subPct": [1] * blanks, "counted": [True] * blanks,
                "isObjective": [True] * blanks, "firstSubmit": False,
                "submitInfo": submit_info
            }

        ques_datas, is_completed, judges = [], [], []
        for idx in range(n):
            qid = str(instance_ids[idx])
            ans = answers_list[idx]
            q_type = sub_types[idx]
            children_list = []
            for i, val in enumerate(ans):
                child = {"value": val, "isDone": True, "isRight": True, "replyCategory": "objective"}
                if i < len(extra_list) and extra_list[i]:
                    child["extra"] = extra_list[i]
                children_list.append(child)
                is_completed.append(True)
                judges.append({
                    "value": ",".join(val) if isinstance(val, list) else str(val),
                    "question_type": q_type.replace('_', '-'),
                    "reply_type": q_type.replace('_', '-'),
                    "versions": {"course": 123290, "group": 1, "template": 1, "answer": 3, "content": 0},
                    "payloads": []
                })
            answer_obj = {"value": [], "children": children_list, "progress": {}, "record": {"url": ""}}
            answer_str = json.dumps(answer_obj, separators=(',', ':'))
            context_str = json.dumps({"state": "submitted"})
            ques_datas.append({
                "courseAnswer": course_answer_map[qid],
                "courseAnswerMap": course_answer_map,
                "instanceId": qid,
                "answer": answer_str,
                "context": context_str,
                "contextVersion": 1,
                "answerVersion": 0
            })

        submit_type = 1
        body = {
            "quesDatas": ques_datas,
            "groupId": task_id,
            "isCompleted": is_completed,
            "thirdPartyJudges": json.dumps(judges, separators=(',', ':')),
            "submitType": submit_type,
            "hideLoading": False,
            "associationGroupId": "",
            "courseId": self.course_instance_id,
            "openId": self.open_id,
            "version": "default"
        }
        return body

    # ================= 核心任务处理 =================

    def process_task(self, group_node: dict, ancestors: list) -> bool:
        """
        处理单个任务节点
        ancestors: 祖先节点链，用于构建完整路径
        返回 True 表示任务被成功处理 (提交或跳过)
        """
        task_id = group_node["id"]
        base_str = group_node.get("base", "")
        question_num = group_node.get("question_num", 1)
        base_list = parse_base_list(base_str, question_num)
        category = self.classify_task(base_str)

        # ---------- 构建完整路径 ----------
        path_parts = []
        for n in ancestors:
            role = n.get("role", "")
            if role in ("unit", "section", "node"):
                cap = n.get("caption", "")
                name = n.get("name", "")
                if cap:
                    path_parts.append(f"[{cap}] {name}".strip())
                else:
                    path_parts.append(name)
        group_name = group_node.get("name", "")
        full_path = " > ".join(path_parts + [group_name])

        # 已完成的任务直接跳过
        if self.task_completion.get(task_id) is True:
            print(f"[已完成] {full_path}")
            return True

        # ================= 复合题型处理 =================
        if len(base_list) > 1:
            print(f"[复合] {full_path}")
            ans = self.get_answer(task_id)
            if not ans:
                print("    ⚠️ 未获取到答案，跳过")
                self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                return False

            sub_types = base_list
            # 检查是否包含未知子题型，根据 SKIP_INVALID 决定是否跳过整个复合题
            for t in sub_types:
                if t not in PRESET_MODES and t not in OBJECTIVE_TYPES and t not in ORAL_TYPES \
                        and t != DISCUSSION_TYPE and t != EXIT_TICKET_TYPE and t != FILE_UPLOAD_TYPE \
                        and t not in SUBJECTIVE_TYPES:
                    if SKIP_INVALID:
                        print(f"    复合题包含未知子题型 '{t}'，SKIP_INVALID=True，跳过整个复合题")
                        self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                        return False
                    else:
                        print(f"    复合题包含未知子题型 '{t}'，SKIP_INVALID=False，将尝试提交")

            # 1. multichoice,multiFileUpload
            if set(sub_types) == {"multichoice", "multiFileUpload"}:
                content = self.get_content(task_id)
                options = []
                if content and content.get("children"):
                    opts = content["children"][0].get("options", [])
                    options = [o["name"] for o in opts]
                if not options:
                    options = ["A"]  # 保底
                # 多选部分随机选一个
                selected = [random.choice(options)]
                ans[0]["answer"] = json.dumps({"children": [{"answers": selected}]})
                # 文件上传部分：根据开关决定是否上传空文件
                if COMPOUND_ALLOW_EMPTY or UPLOAD_EMPTY_FILE:
                    token, key = self.get_upload_token()
                    if token and key:
                        up_key = self.upload_file(token, key)
                        if up_key:
                            ans[1]["answer"] = json.dumps({"children": [{"value": [up_key], "isDone": True}]})
                        else:
                            ans[1]["answer"] = json.dumps({"children": [{}]})
                    else:
                        ans[1]["answer"] = json.dumps({"children": [{}]})
                else:
                    print("    ⚠️ 不允许空上传，跳过复合题")
                    self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                    return False
                body = self.build_compound_submit_body(group_node, ans, sub_types)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
                else:
                    self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                    return False

            # 2. basic-scoop-content,oral-sentence
            elif set(sub_types) == {"basic-scoop-content", "oral-sentence"}:
                if not COMPOUND_ALLOW_EMPTY:
                    print("    ⚠️ 不允许空提交口语子题，跳过复合题")
                    self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                    return False
                body = self.build_compound_submit_body(group_node, ans, sub_types)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
                else:
                    self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                    return False

            # 3. multichoice,short_answer (Unit6 的特殊组合)
            elif set(sub_types) == {"multichoice", "short_answer"}:
                body = self.build_compound_submit_body(group_node, ans, sub_types)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
                else:
                    self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                    return False

            else:
                print("    ⚠️ 不支持的复合题型组合，跳过")
                self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})
                return False

        # ================= 单一题型处理 =================
        def record_and_fail():
            self.non_objective_tasks.append({"path": full_path, "id": task_id, "type": base_str})

        # 口语类
        if category == "oral":
            if SKIP_ORAL_TYPES:
                print(f"[跳过口语] {full_path}")
                record_and_fail()
                return False
            if ORAL_SUBMIT_EMPTY:
                print(f"[口语空提交] {full_path}")
                body = self.build_simple_submit_body(group_node, [], base_list)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
                record_and_fail()
                return False
            else:
                print(f"[跳过口语] {full_path}")
                record_and_fail()
                return False

        # 学习模式 (纯浏览)
        elif category == "preset":
            print(f"[学习] {full_path}")
            body = self.build_simple_submit_body(group_node, [], base_list)
            if self.submit(body):
                self.wait_if_needed()
                return True
            record_and_fail()
            return False

        # 客观题 (有标准答案)
        elif category == "objective":
            print(f"[答题] {full_path}")
            ans = self.get_answer(task_id)
            if ans:
                body = self.build_simple_submit_body(group_node, ans, base_list)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
            print("    ⚠️ 答案获取失败")
            record_and_fail()
            return False

        # 主观题 (简答)
        elif category == "subjective":
            if SKIP_SUBJECTIVE:
                print(f"[跳过主观] {full_path}")
                record_and_fail()
                return False
            print(f"[主观] {full_path}")
            ans = self.get_answer(task_id)
            has_valid = False
            if ans:
                for item in ans:
                    if item.get("answer") or item.get("analysis"):
                        has_valid = True
                        break
            if has_valid:
                body = self.build_simple_submit_body(group_node, ans, base_list)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
            # 无有效答案，尝试 AI
            if AI_ENABLED:
                content = self.get_content(task_id)
                prompt = ""
                if content:
                    prompt = content.get("direction", {}).get("text", "")
                    for c in content.get("contents", []):
                        if c.get("text"):
                            prompt += "\n" + c["text"]
                ai_ans = retry_call_ai(prompt.strip(), SYSTEM_PROMPT_SUBJECTIVE, "主观题") if prompt.strip() else None
                if ai_ans:
                    ans_data = [{"id": 0, "answer": json.dumps({"children": [{"answers": [ai_ans]}]}), "analysis": ""}]
                    body = self.build_simple_submit_body(group_node, ans_data, base_list)
                    if self.submit(body):
                        self.wait_if_needed()
                        return True
            if SUBJECTIVE_ALLOW_EMPTY:
                body = self.build_simple_submit_body(group_node, [], base_list)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
            print("    ⚠️ 无可用答案且不允许空提交")
            record_and_fail()
            return False

        # 讨论题
        elif category == "discussion":
            if DISCUSSION_SKIP_CONTENT_SUBMIT_EMPTY:
                print(f"[讨论空标记] {full_path}")
                empty_body = {
                    "quesDatas": [], "groupId": task_id, "isCompleted": [],
                    "thirdPartyJudges": "[]", "submitType": 2, "hideLoading": True,
                    "associationGroupId": "", "courseId": self.course_instance_id,
                    "openId": self.open_id, "version": "default"
                }
                if self.submit(empty_body):
                    self.wait_if_needed()
                    return True
                record_and_fail()
                return False
            if AI_ENABLED and DISCUSSION_AI:
                topic_id = self.get_discussion_topic_id(task_id)
                if topic_id and self.check_already_replied(topic_id):
                    print(f"[已完成] {full_path}")
                    self.wait_if_needed()
                    return True
                print(f"[讨论AI] {full_path}")
                content = self.get_content(task_id)
                prompt = ""
                if content:
                    prompt = content.get("direction", {}).get("text", "")
                    for c in content.get("contents", []):
                        if c.get("text"):
                            prompt += "\n" + c["text"]
                ai_ans = retry_call_ai(prompt.strip(), SYSTEM_PROMPT_DISCUSSION, "讨论题") if prompt.strip() else None
                if ai_ans:
                    while True:
                        topic_id = topic_id or self.get_discussion_topic_id(task_id)
                        if topic_id and self.submit_discussion_reply(topic_id, ai_ans):
                            break
                        print("    ⚠️ 讨论回复提交失败")
                        if not ask_skip_or_exit("    是否重试回复提交？(y跳过/n重试): "):
                            record_and_fail()
                            return False
                    empty_body = {
                        "quesDatas": [], "groupId": task_id, "isCompleted": [],
                        "thirdPartyJudges": "[]", "submitType": 2, "hideLoading": True,
                        "associationGroupId": "", "courseId": self.course_instance_id,
                        "openId": self.open_id, "version": "default"
                    }
                    if self.submit(empty_body):
                        self.wait_if_needed()
                        return True
                if DISCUSSION_ALLOW_EMPTY:
                    body = self.build_simple_submit_body(group_node, [], [DISCUSSION_TYPE])
                    if self.submit(body):
                        self.wait_if_needed()
                        return True
                print(f"[跳过讨论] {full_path}")
                record_and_fail()
                return False
            if DISCUSSION_ALLOW_EMPTY:
                print(f"[讨论空提交] {full_path}")
                body = self.build_simple_submit_body(group_node, [], [DISCUSSION_TYPE])
                if self.submit(body):
                    self.wait_if_needed()
                    return True
            print(f"[跳过讨论] {full_path}")
            record_and_fail()
            return False

        # 出口问卷
        elif category == "exit_ticket":
            if EXIT_TICKET_ALLOW_EMPTY:
                print(f"[出口问卷] {full_path}")
                empty_body = {
                    "quesDatas": [], "groupId": task_id, "isCompleted": [],
                    "thirdPartyJudges": "[]", "submitType": 2, "hideLoading": True,
                    "associationGroupId": "", "courseId": self.course_instance_id,
                    "openId": self.open_id, "version": "default"
                }
                if self.submit(empty_body):
                    self.wait_if_needed()
                    return True
                record_and_fail()
                return False
            else:
                print(f"[跳过出口问卷] {full_path}")
                record_and_fail()
                return False

        # 文件上传 (单一)
        elif category == "file_upload":
            if UPLOAD_EMPTY_FILE:
                print(f"[上传空文件] {full_path}")
                token, key = self.get_upload_token()
                if token and key:
                    up_key = self.upload_file(token, key)
                    if up_key:
                        ans_data = [{"id": 0, "answer": json.dumps({"children": [{"value": [up_key], "isDone": True}]}), "analysis": ""}]
                        body = self.build_simple_submit_body(group_node, ans_data, [FILE_UPLOAD_TYPE])
                        if self.submit(body):
                            self.wait_if_needed()
                            return True
            print(f"[跳过上传] {full_path}")
            record_and_fail()
            return False

        # 未知题型
        elif category == "unknown":
            if SKIP_INVALID:
                print(f"[跳过未知] {full_path}")
                record_and_fail()
                return False
            print(f"[尝试未知] {full_path}")
            ans = self.get_answer(task_id)
            if ans:
                body = self.build_simple_submit_body(group_node, ans, base_list)
                if self.submit(body):
                    self.wait_if_needed()
                    return True
            print("    ⚠️ 未知题型无答案，跳过")
            record_and_fail()
            return False

    # ================= 主流程 =================

    def run(self):
        global AI_ENABLED
        if not self.login():
            return

        # AI 连通性检测，支持重试或继续
        if AI_ENABLED:
            while True:
                if test_ai_connection():
                    break
                c = input("AI模型不可用，是否重试？(y/n): ").strip().lower()
                if c not in ('y', 'yes'):
                    cont = input("是否继续运行脚本？（主观题/讨论题将无法自动生成答案）(y/n): ").strip().lower()
                    if cont in ('y', 'yes'):
                        AI_ENABLED = False
                        break
                    else:
                        print("已取消操作，退出。")
                        return

        if not self.select_course():
            return
        confirm = input("是否开始自动完成任务？(y/n): ").strip().lower()
        if confirm not in ('y', 'yes'):
            print("已取消操作，退出。")
            return
        if not self.fetch_structure():
            return
        self.fetch_task_completion()

        groups = self.collect_groups()
        total = len(groups)
        if total == 0:
            print("没有任务，请检查课程结构。")
            return

        print(f"\n共 {total} 个任务，开始处理...\n")
        success = fail = 0
        for i, (g, anc) in enumerate(groups, 1):
            print(f"[{i}/{total}]", end=" ")
            try:
                if self.process_task(g, anc):
                    success += 1
                else:
                    fail += 1
            except Exception as e:
                print(f"    ❌ 任务异常: {e}")
                import traceback
                traceback.print_exc()
                cont = input("是否继续处理剩余任务？(y/n): ").strip().lower()
                if cont not in ('y', 'yes'):
                    print("用户取消，退出。")
                    break
                fail += 1
            time.sleep(1)

        print(f"\n处理完毕：成功 {success}，跳过/失败 {fail}")

        if self.non_objective_tasks:
            print("\n" + "=" * 60)
            print("以下任务未完成且无法自动处理，需手动完成：")
            print("=" * 60)
            for info in self.non_objective_tasks:
                print(f"{info['path']}")
                print(f"  ID: {info['id']}  题型: {info['type']}")
        else:
            print("\n所有未完成任务已自动处理完毕！")

        input("\n按回车键退出...")


if __name__ == "__main__":
    bot = UnipusBot()
    bot.run()