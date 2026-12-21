from __future__ import annotations

from inno_scout.contracts.models import Playbook, PlaybookRule, RiskLevel


def default_playbook() -> Playbook:
    """默认企业合同审查 Playbook（甲方/采购方立场，22 条红线与兜底条款）。"""
    rules = [
        PlaybookRule(
            id="PB-PAY-01",
            topic="payment",
            title="付款节点与比例",
            stance="预付款不超过合同总额 30%，尾款不低于 10% 且与验收合格挂钩。",
            check_hint="核对付款比例、付款节点是否与交付/验收进度匹配，是否存在全额预付或验收前付清。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-PAY-02",
            topic="payment",
            title="付款前提与验收挂钩",
            stance="每笔付款必须有明确前提：验收合格、交付物齐备、合规发票。",
            check_hint="检查付款条款是否约定了验收流程与验收标准，是否存在“签约即付清”或无条件付款。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-PAY-03",
            topic="payment",
            title="逾期付款责任",
            stance="我方逾期付款的违约金/利息应合理（不超过 LPR 的 1.5 倍）；对方违约时我方可暂停付款。",
            check_hint="检查逾期付款违约金比例是否过高，是否赋予对方因轻微逾期而中止履行或解除合同的权利。",
            default_severity=RiskLevel.LOW,
        ),
        PlaybookRule(
            id="PB-PAY-04",
            topic="payment",
            title="发票与税务",
            stance="明确增值税专用发票类型、税率、开票时点，原则上先票后款。",
            check_hint="检查是否约定发票类型、税率、开票时点，以及开票与付款的先后顺序。",
            default_severity=RiskLevel.LOW,
        ),
        PlaybookRule(
            id="PB-LIA-01",
            topic="liability",
            title="违约金对等与上限",
            stance="双方违约金应对等；我方违约金总额不超过合同总额的 20%，并设置累计上限。",
            check_hint="检查违约金比例是否过高（>20%/日万分之五以上）、是否只约束我方、是否缺少累计上限。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-LIA-02",
            topic="liability",
            title="赔偿范围排除间接损失",
            stance="任何一方不对间接损失、可得利益损失、数据损失承担责任（故意或重大过失除外）。",
            check_hint="检查赔偿条款是否包含间接损失、可得利益、商誉损失等无限责任表述，是否缺少责任排除。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-LIA-03",
            topic="liability",
            title="责任上限",
            stance="约定赔偿责任总额上限（不超过合同总额或已支付费用）。",
            check_hint="检查是否约定责任上限，是否对人身损害、故意或重大过失等法定不可限责情形作除外。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-LIA-04",
            topic="liability",
            title="单方免责与不可抗力",
            stance="不可抗力范围不得过宽，排除情形需对等；不得出现单方免责条款。",
            check_hint="检查是否存在仅免除对方责任、扩大不可抗力范围或排除我方救济权利的条款。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-TER-01",
            topic="termination",
            title="单方解除权",
            stance="对方的单方解除权限于根本违约/重大违约并给予合理补救期；我方应有对等解除权。",
            check_hint="检查对方是否享有任意解除权/无理由解除权，是否未给予我方补救期，解除权是否对等。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-TER-02",
            topic="termination",
            title="自动续约",
            stance="自动续约须提前书面通知（≥30 天），未经我方书面确认不得自动续期或涨价。",
            check_hint="检查是否存在自动续约、自动续期、到期默认延续或自动涨价条款。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-TER-03",
            topic="termination",
            title="提前解约的代价",
            stance="明确提前解约违约金与已付款项处理，避免已付款项不予退还。",
            check_hint="检查提前解除/终止时的违约金、已付款项是否退还、未履行部分如何结算。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-IP-01",
            topic="ip",
            title="知识产权归属",
            stance="定制交付物知识产权在付清全款后归我方所有；对方仅保留背景知识产权并授予我方永久、不可撤销、可转授权的许可。",
            check_hint="检查交付成果、定制开发成果的知识产权归属，是否归对方所有或未约定归属。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-IP-02",
            topic="ip",
            title="知识产权侵权担保",
            stance="对方保证交付物不侵犯第三方知识产权，并承担侵权索赔的全部责任。",
            check_hint="检查是否有知识产权不侵权保证与侵权赔偿（indemnity）条款。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-CONF-01",
            topic="confidentiality",
            title="保密义务期限与例外",
            stance="保密期限合理（3–5 年，商业秘密长期），明确例外情形（已公开、合法获得、法定披露）。",
            check_hint="检查保密期限是否过长/无限期，是否缺少已公开、合法获得、依法披露等例外。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-CONF-02",
            topic="confidentiality",
            title="保密信息定义过宽",
            stance="不得要求我方对对方单方主观认定为保密的信息一律承担保密义务。",
            check_hint="检查保密信息定义是否包含“对方认为应保密的一切信息”等单方主观、无边界的表述。",
            default_severity=RiskLevel.LOW,
        ),
        PlaybookRule(
            id="PB-COM-01",
            topic="compliance",
            title="数据合规与个人信息",
            stance="涉及个人信息/数据的，须符合《个人信息保护法》《数据安全法》，明确处理目的、范围、安全措施与数据出境限制。",
            check_hint="检查是否涉及个人信息处理、数据出境、数据安全责任与合规义务分配。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-COM-02",
            topic="compliance",
            title="反商业贿赂与廉洁",
            stance="双方遵守反腐败/反商业贿赂义务，违反时我方有权解除合同。",
            check_hint="检查是否有反腐败、反商业贿赂、廉洁条款及违约解除权。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-DIS-01",
            topic="dispute",
            title="争议解决与管辖",
            stance="优先约定我方所在地有管辖权的人民法院；仲裁须明确仲裁机构与仲裁规则。",
            check_hint="检查管辖法院/仲裁机构是否约定明确、是否对我不利（对方所在地、境外仲裁）。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-DIS-02",
            topic="dispute",
            title="适用法律",
            stance="适用中华人民共和国法律。",
            check_hint="检查适用法律是否为中国法律，是否约定境外法律或缺失。",
            default_severity=RiskLevel.LOW,
        ),
        PlaybookRule(
            id="PB-GEN-01",
            topic="other",
            title="缺失必备条款",
            stance="合同应包含：标的/价款、付款、交付与验收、违约责任、知识产权、保密、争议解决、生效与终止等必备条款。",
            check_hint="通读全文，检查是否缺少上述任一类必备条款。",
            default_severity=RiskLevel.HIGH,
            red_line=True,
        ),
        PlaybookRule(
            id="PB-GEN-02",
            topic="other",
            title="合同变更与转让限制",
            stance="未经我方书面同意，对方不得将合同权利义务全部或部分转让或分包给第三方。",
            check_hint="检查是否存在对方可自由转让、分包或变更合同的条款。",
            default_severity=RiskLevel.MEDIUM,
        ),
        PlaybookRule(
            id="PB-GEN-03",
            topic="other",
            title="通知与送达",
            stance="明确双方通知送达地址、联系人及送达生效方式（邮件/书面）。",
            check_hint="检查是否约定通知与送达条款、联系人及送达生效时点。",
            default_severity=RiskLevel.LOW,
        ),
    ]
    return Playbook(rules=rules)


def render_playbook_markdown(playbook: Playbook) -> str:
    """把 Playbook 渲染成 Markdown（供外部 CLI 引擎阅读）。"""
    lines = [
        f"# 合同审查 Playbook：{playbook.name}（v{playbook.version}）",
        f"- 我方立场：{playbook.side}",
        "",
        "每条规则给出：规则 ID、主题、默认风险级别、我方立场（stance）与检查要点（check_hint）。",
        "",
    ]
    for rule in playbook.rules:
        flag = "【红线】" if rule.red_line else ""
        lines.append(f"## {rule.id} {flag}{rule.title}")
        lines.append(f"- topic: {rule.topic}")
        lines.append(f"- default_severity: {rule.default_severity.value}")
        lines.append(f"- 我方立场: {rule.stance}")
        lines.append(f"- 检查要点: {rule.check_hint}")
        lines.append("")
    return "\n".join(lines)


def lookup_rules(playbook: Playbook, query: str) -> list[PlaybookRule]:
    """按 topic 或关键词检索规则（供内置 Agent 工具 lookup_playbook 使用）。"""
    q = (query or "").strip().lower()
    if not q:
        return list(playbook.rules)
    matched: list[PlaybookRule] = []
    for rule in playbook.rules:
        haystack = " ".join(
            [rule.id, rule.topic, rule.title, rule.stance, rule.check_hint]
        ).lower()
        if q in rule.topic.lower() or q in haystack:
            matched.append(rule)
    return matched
