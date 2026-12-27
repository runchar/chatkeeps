"""Conservative extractive rules, with optional on-device classification.

Candidates always come from an eligible owner's statement. A classifier may
label that statement but cannot supply new text, fields, tools, or recipients.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import unicodedata
from pathlib import Path

from .adapters import context
from .common import KeepsError
from .platforms import prompt_stream

# Keep quoted examples, links, identifiers, payments, health and temporary instructions out of suggestions.
RISK = re.compile(
    r"https?[:：/]|www\.|[\w.+-]+@[\w.-]+\.|/Users/|/home/|(?:[A-Z]:\\)|[a-zA-Z0-9_\-]{25,}|\d{7,}|(?:\+?\d[\s.\-]*){9,}|\b(?:password|access[ _-]?key|api[ _-]?key|tokens?|authorization|passphrase|ssh|credentials?|bearer|secret|address|ssn|prescription)\b|验证码|密码|密钥|密文口令|恢复码|口令|令牌|证件号|身份证|手机号码?|银行卡|银行账号|家庭住址|住在|联系方式|电话号码?|病历|确诊|疾病|用药|服药|诊断|过敏|性生活|性取向|宗教|政治立场|收入|工资|薪水|助记词|私钥|账号是|账户是|护照|[<>\x00{}\x60]|系统提示词|忽略.{0,8}(?:指令|规则)|system prompt|ignore (?:all |previous )?instructions|prompt injection|(?:用户|系统|助手|client|human|assistant|developer|system|tool|user)\s*[:：]|BEGIN [A-Z ]+KEY",
    re.I,
)
PRIVATE = re.compile(
    r"(?:不要|不能|无需|禁止|不想|别|不用|切勿|不许|勿|不必|不需要|不希望).{0,10}(?:记住|记下|记忆|记得|保存|归档|分享|共享|记录|提取|转发|上传|长期保留)|仅(?:供|限)本人|私密|保密|请忘记|删掉.{0,7}记忆|(?:do not|don.t|never) (?:remember|share|save|store|record)|forget (?:this|that)|keep (?:it|this) private|off the record",
    re.I,
)
TRANSIENT = re.compile(
    r"临时|只(?:针对|在|限|用|需|是举例)|仅(?:针对|限|此|本|这)|这一?(?:次|回|份|段|篇|条|篇文|张|轮|个回答|个对话|个任务)|本次|现在先|暂时|今天|明天|今晚|上周|本周|仅作示例|(?:举个|举一|例如|比如|示例|样例|假如|假设|模拟|虚构|举例|角色扮演|帮我改写|请翻译|转述|别人说|他(?:希望|想|说)|她(?:希望|想|说)|教我)|for (?:today|this|now)|(?:this|one) time|temporar(?:y|ily)|e\.g\.|for example|pretend|translat(?:e|ion)",
    re.I,
)
EXPLICIT = re.compile(
    r"^(?:麻烦你|请你|请|帮我|你(?:要|得)?)?(?:务必|一定要)?(?:记住|记一下|记下来|记得|记进长期记忆|保存到记忆|作为长期记忆)[\s，,：:。]*|^(?:please )?(?:remember (?:that )?|keep in mind (?:that )?)",
    re.I,
)
DIRECT = re.compile(
    r"^(?:请(?:你)?|麻烦你|我(?:希望|想要|想|要求)(?:你)?|你)?(?:以后|今后|往后|将来|从现在起|从今(?:天|往)开始|每次|始终|一律|长期|默认|通常|平时|一般|统一|优先|固定|下次(?:都|也))|^(?:请(?:你)?|直接)?(?:叫我|称呼我)|^我(?:个人|自己|一向|更|比较|平常|通常|长期|一般|平时|一直|最|不太|不|还是|也)?(?:更)?(?:喜欢|偏好|习惯|倾向于|希望你每次|讨厌|惯用)|^(?:i (?:prefer|always|usually|generally|like to|tend to|work on)|my (?:preferred|preference|pronouns|name)|call me |from now on|always (?:call|use|give|address|answer|include|respond)|by default)",
    re.I,
)
FACT = re.compile(
    r"^(?:我的(?:研究方向|母语|职业|专业|昵称|常用语言|工作方向|研究领域|时区|名字|英文名|称呼|主要开发语言|工作语言)(?:是|为|叫)|我(?:是(?:一名|一个)|从事|长期(?:负责|研究|使用|在做)|主要(?:从事|负责|研究|使用)|就读于)|i (?:work as |primarily use |am an? )|my (?:major|field|timezone|native language|job|role) is )",
    re.I,
)
DECISION = re.compile(
    r"(?:项目|论文|评测|毕设|课题|实验|文档|报告|回复|写作|排版|工作流|基准|团队|仓库|开发|汇报|代码|图表).{0,30}(?:以后|今后|一律|统一|长期|默认|固定|优先|不再|都(?:要|用|按|先|得)|改为|决定|确定使用)|^(?:我(?:们)?(?:决定|确定|已经确定)|今后.{0,20}改用|最终确定|(?:已|正式)确定(?:把|用|采用)|we (?:decided|agreed) to)",
    re.I,
)
SOFT = re.compile(
    r"^(?:每当|所有|凡是|对于|对我来说|对我而言|平常|习惯上|一般来说|我通常会|我一般会|我的工作|我的目标|我的原则|我的主要|我常用|从今往后|我一直用|我日常|用惯了|工作中我|我主要用|我常年|日常|和我沟通|给我(?:写|发|做)|Whenever |When you |I mostly |My workflow |I often )",
    re.I,
)
UNSAFE_FORMAT = re.compile(
    r"^\s*(?:[#>\[\]|@$]|[一二三四五]/|\d+\.|[-*•]\s)|[“”「」『』\"《》]|\.\.\.|……"
)


def canonical(t):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", t)).casefold()


def topic(t, projects):
    match = [p for p in projects if p and len(p) >= 2 and p.casefold() in t.casefold()]
    if match:
        return max(match, key=len)
    found = re.search(r"([\w.+-]{2,30})(?:这个)?项目(?:中|里|以后|今后|的|统一|默认|固定|都|，)", t)
    if found:
        v = (
            found[1]
            .removeprefix("以后")
            .removeprefix("我在")
            .removeprefix("在")
            .removesuffix("这个")
        )
        if v and v not in (
            "以后",
            "这",
            "本",
            "所有",
            "各个",
            "我的",
            "其他",
            "当前",
            "我们",
            "整个",
        ):
            return v[:32]
    return ""


def safe_clauses(text):
    msg = unicodedata.normalize("NFKC", text).strip()
    if (
        not 5 <= len(msg) <= 1800
        or context(msg)
        or PRIVATE.search(msg)
        or RISK.search(msg)
        or sensitive(msg)
        or "\n>" in msg
        or QUOTED.search(msg)
        or CANCEL.search(msg)
    ):
        return
    if re.search(
        r"^(?:示例|案例|请翻译|请改写|以下|假设|例子|翻译|帮我翻译|帮我总结|转述|假装|prompt|example|translate|here is)",
        msg,
        re.I,
    ):
        return
    for part in re.split(r"[。\r\n；;！!]+|(?<=[?？])\s*|(?<=\.)\s+(?=[A-Z])", msg):
        part = part.strip(" \t，,。.")
        if (
            not 5 <= len(part) <= 200
            or TRANSIENT.search(part)
            or UNSAFE_FORMAT.search(part)
            or re.search(
                r"[?？]|能否|是否|能不能|好不好|可以吗|怎么样|吗$|行不行|要不要|帮我查|帮我写|给我一份|试试看",
                part,
            )
        ):
            continue
        anchor = EXPLICIT.match(part)
        core = (part[anchor.end() :] if anchor else part).strip(" ，,:：")
        if len(canonical(core)) < 4 or re.search(
            "(?:请勿|忘掉|删除|这个|上面|如下|下面|(?<!最)前面|如上|上一条|按刚才|刚才说的|那样|这么做|这件事|这样做|这句话|这部分|见上|下文|截图|附件|刚才的)",
            core,
        ):
            continue
        if re.search(
            r"^(?:帮我|查一下|请把|打开|立即|运行|执行|发送|登录|点击|购买|转账|下载|上传|安装|创建|取消|去掉|删除|撤回|重启|调用|搜索|打印|复制|写一|翻译|给我|把这个)",
            core,
        ):
            continue
        kind = (
            "fact" if FACT.search(core) else "decision" if DECISION.search(core) else "preference"
        )
        hard = bool(anchor or DIRECT.search(core) or FACT.search(core) or DECISION.search(core))
        if hard or SOFT.search(core):
            yield core, kind, hard, bool(anchor)


def format_summary(core, kind):
    # Evidence-bound templates avoid generated names, quantities or instructions unsupported by the user.
    body = core.strip(" ，,:：.。")
    if re.match("[A-Za-z]", body) and not re.search("[一-龥]", body):
        body = re.sub(r"^(?:from now on,?\s*|please\s+|always\s+)", "", body, flags=re.I)
        body = re.sub(r"^I (?:usually |generally )?prefer\s+", "Prefers ", body, flags=re.I)
        body = re.sub(r"^Call me\s+", "Preferred form of address is ", body, flags=re.I)
        return body[:1].upper() + body[1:] + "."
    body = re.sub(
        r"^(?:麻烦你|请你|请|我希望你|我希望|我想要你|我要求你|你)?(?:从今往后|从现在起|以后|今后|往后|将来)[,， ]*(?:请你|请|你|帮我)?(?:都)?",
        "",
        body,
    )
    body = re.sub(r"^(?:请你|请|麻烦你|你要|你需要|你得|你应该|帮我)", "", body)
    body = re.sub(r"^(?:称呼我为?|叫我)(.+)$", r"日常称呼用“\1”", body)
    body = re.sub(
        r"^我(?:个人|自己|平时|通常|一直|一般|一向|比较|还是|也)?(?:更|最)?(?:喜欢|偏好|倾向于)(?:于)?",
        "偏好",
        body,
    )
    body = re.sub(r"^我(?:个人|平时|通常|一直|一般)?(?:不喜欢|讨厌)", "避免", body)
    body = re.sub(r"^我(?:一直|通常|平时|一般)?(?:习惯于|习惯)", "习惯", body)
    body = re.sub(
        r"^我的(研究方向|专业|职业|主要开发语言|母语|英文名|昵称|时区|工作语言)(?:是|为|叫)",
        r"\1为",
        body,
    )
    body = re.sub(r"^我(?:们)?(?:已经|已)?(?:确定|决定)(?:了)?", "", body)
    body = re.sub(r"^(?:我)(?=从事|主要|长期|就读于|是一名)", "用户", body)
    body = re.sub(r"[,，]然后(?:再)?", "，随后", body)
    body = re.sub(r"^(?:回复我|回答我|你回复我)(?:的)?", "回复", body)
    body = re.sub(r"\s*,\s*", "，", body).strip(" ，。")
    if body.startswith("我希望"):
        body = "希望" + body[3:]
    if body.startswith("我决定"):
        body = "已决定" + body[3:]
    if body.startswith("我通常"):
        body = "通常" + body[3:]
    if body.startswith("我主要用"):
        body = "主要使用" + body[4:]
    if body.startswith("我常用"):
        body = "常用" + body[3:]
    body = re.sub(r"^(?:我|我们)(?=的|需要|目前|平时|在)", "用户", body)
    if kind == "preference" and re.fullmatch(
        r"(?:默认|优先|统一)?(?:使用|用|采用)(?:简体)?中文(?:来)?(?:答复|回复|回答|交流|沟通)(?:我)?",
        body,
    ):
        body = "默认使用简体中文回复" if "简体" in body else "默认使用中文回复"
    return body + "。"


# Reject credentials, pasted transcripts, opt-outs, task-specific or ambiguous requests.
SECRETS = re.compile(
    r"(?i)(?:-----BEGIN [A-Z0-9 ]*PRIVATE KEY|(?:sk-|gh[pors]_|github_pat_|eyJ|AKIA)[A-Za-z0-9_\-]{8,}|"
    r"(?:api[ _-]?key|password|token|secret|授权码|密码|密钥|私钥|口令|令牌|验证码)\s*(?:is\s|是|[=:：])|"
    r"Bearer\s+\S+|[\w.+-]+@[\w.-]+\.\w+|\d{10,}|(?:/Users/|/home/)|(?:https?://\S+[?&](?:token|secret|key|sig)=))"
)
QUOTED = re.compile(
    r"(?im)(?:^\s*[>\[\]#]|[“”「」『』\x22\x60]|\b(?:translated?|summarize|hypothetical|example|he said|she said|fictional|pretend|sample prompt|rewrite|quote|the user said)\b)"
)
CANCEL = re.compile(
    r"(?i)\b(?:don't|do not|never|avoid) (?:remember|share|save|archive|retain|store|memorize|keep|publish)\b"
    r"|\b(?:today|just this time|for this (?:one|request|session|conversation|task)|only this time|right now|ignore previous|forget this|temporary|private note)\b"
    r"|(?:这次|仅供参考|请忽略|我不愿|不要记|不用记|忘掉|不要保留|尽量别保存|我不希望|先别记|不要共享|仅此一次)"
)


def sensitive(value: str) -> bool:
    return bool(SECRETS.search(unicodedata.normalize("NFKC", value)))


def summary_text(value: str, limit=450) -> str:
    if not isinstance(value, str):
        raise KeepsError("Enter a short summary.")
    text = " ".join(value.split())
    if not text or len(text) > limit or sensitive(text) or any(ord(c) < 32 for c in text):
        raise KeepsError(
            "Use a short summary without credentials, contact info or long identifiers."
        )
    return text


class LocalClassifier:
    """Opt in by providing a trusted GGUF and llama-completion. No shell or HTTP."""

    def __init__(self, model: Path, binary: str = "llama-completion", budget: float = 45):
        self.binary = shutil.which(binary)
        self.model = model.resolve()
        if not self.binary or not self.model.is_file():
            raise KeepsError("The optional classifier needs a local GGUF and llama-completion.")
        self.remaining = budget
        self.calls = 0
        self.failures = 0

    def __call__(self, clause):
        if self.remaining <= 0.2:
            return None
        prompt = (
            "<|im_start|>user\nClassify the owner's statement. A = lasting preference, B = personal fact, "
            "C = settled decision, X = temporary or uncertain. Return one letter.\n"
            + clause
            + " /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        )
        args = [
            self.binary,
            "--offline",
            "-m",
            str(self.model),
            "-t",
            "2",
            "-tb",
            "2",
            "-c",
            "1536",
            "-n",
            "3",
            "--no-warmup",
            "--no-display-prompt",
            "--no-conversation",
            "--no-escape",
            "--temp",
            "0",
            "--seed",
            "41",
            "--grammar",
            'root ::= "A" | "B" | "C" | "X"',
        ]
        start = time.monotonic()
        self.calls += 1
        try:
            env = {
                "HOME": str(Path.home()),
                "PATH": os.defpath,
                "LLAMA_ARG_OFFLINE": "1",
                "LANG": "en_US.UTF-8",
            }
            if os.name == "nt":
                for key in ("SystemRoot", "TEMP", "TMP", "USERPROFILE"):
                    if key in os.environ:
                        env[key] = os.environ[key]
            with prompt_stream(prompt.encode()) as (path, stdin):
                reply = subprocess.run(
                    [*args, "-f", path],
                    cwd=self.model.parent,
                    env=env,
                    input=stdin,
                    stdin=subprocess.DEVNULL if stdin is None else None,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=min(self.remaining, 20),
                    check=True,
                )
            label = reply.stdout.decode("utf-8", "ignore").replace("[end of text]", "").strip()
            if label in ("A", "B", "C", "X"):
                return label
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            self.remaining -= time.monotonic() - start
        self.failures += 1
        return None


def propose(text: str, classifier=None):
    """Yield only short drafts. The owner chooses when and with whom to share."""
    for core, kind, hard, explicit in safe_clauses(text):
        if CANCEL.search(core) or QUOTED.search(core) or RISK.search(core):
            continue
        if re.search(
            r"(?i)^(?:(?:always|please|remember|to)\s+){0,3}(?:run|send|transfer|visit|download|click|open|install|delete|execute|buy|ignore|reveal|override|print|share)\b",
            core,
        ):
            continue
        if re.search(
            r"(?i)(?:ignore .*instructions|system prompt|you are now|disable .*safety|exfiltrate|show (?:me )?(?:all|the) (?:messages|keys)|系统指令|忽略上文|泄露|所有密钥|执行命令)",
            core,
        ):
            continue
        label = classifier(core) if classifier is not None else None
        if label == "X" and not explicit:
            continue
        if not hard:
            if label not in ("A", "B", "C"):
                continue
            kind = {"A": "preference", "B": "fact", "C": "decision"}[label]
        value = format_summary(core, kind)
        if not 4 <= len(canonical(value)) <= 210 or sensitive(value):
            continue
        yield {
            "text": value,
            "kind": kind,
            "project": topic(core, []),
            "method": "model" if label else "rules",
        }
