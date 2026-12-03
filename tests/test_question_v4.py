"""Behavioral unit tests for `lj-question v4.0` Night/Day two-phase validators."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
Q_SCRIPTS = SUITE / "lj-question" / "scripts"
if str(Q_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(Q_SCRIPTS))

from validate_pool import validate_pool_text  # noqa: E402
from validate_select import validate_select_text  # noqa: E402


class TestQuestionV4NightDayProtocol(unittest.TestCase):
    def test_night_mode_accepts_unranked_anomaly_pool_and_blocks_premature_ranking(self) -> None:
        good_night = """## Night-Mode Pool (暗夜探索账本 · 不排序)

A1. 高海拔红外相机夜间探测率在满月后 48 小时异常骤降 · 来源: 原始野外日志 · 异常: 非线性相位滞后，与光照单调假设不符 · 接地状态: grounded · 新颖性: ⚠待核
N1. 捕食者-猎物博弈借用排队论拥堵相变骨架 · 来源: 远域结构映射 · 共享结构: 到达率超过避难所容量阈值后触发尾部聚集，断点为多通道扩散 · 接地状态: speculative · 新颖性: ⚠待核
"""
        self.assertEqual(validate_pool_text(good_night), [])

        ranked_night = """## Night-Mode Pool
Rank #1
A1. 某候选问题 · 来源: 文献 · 异常: 离群点 · 接地状态: grounded · 新颖性: ⚠待核
"""
        errs = validate_pool_text(ranked_night)
        self.assertTrue(any("unranked" in e.lower() for e in errs), errs)

    def test_day_mode_accepts_honest_descriptive_exit_without_forcing_causal_hypothesis(self) -> None:
        good_desc = """## Research Question
目标类型: description
descriptive_exit: true (诚实描述出口：该区域雪豹历史分布基线尚未摸清，暂不强立因果假说)
- 目标估计量 (Estimand): 1900–2020 年青藏高原东缘各县级网格的雪豹历史出现概率与退缩前沿
- 理论构念 (Construct): 历史种群占据范围
- 代理指标 (Proxy): 博物馆标本、地方志记载与近代红外相机记录
- 错位边界 (Alignment Gap): 历史文献记录偏向人类交通沿线（观测可及性偏倚），不可直接等同于真实密度
- 泛化边界 (Generalizability): 仅限青藏高原东缘 32 个采样县域（站点为随机效应，年代切片为固定效应）
"""
        errors, goal = validate_select_text(good_desc)
        self.assertEqual(goal, "description")
        self.assertEqual(errors, [])

    def test_day_mode_accepts_rigorous_causal_question_with_non_strawman_rival(self) -> None:
        good_causal = """【研究问题】
目标类型: causal
- 自变量 (Predictor): 夜间人工光污染强度（VIIRS 辐射亮度）
- 因变量 (Outcome): 独立声学阵列测得的食虫蝙蝠捕食回声脉冲率
- 理论构念 (Construct): 人工光对捕食活动的因果抑制
- 代理指标 (Proxy): VIIRS 夜间辐射与声学脉冲率
- 错位边界 (Alignment Gap): 卫星栅格分辨率较粗（500m），无法直接反映林下微生境照度；声学脉冲受昆虫密度混杂
- H_alt (竞争假说): 强光吸引趋光昆虫形成局部猎物富集，掩盖或反转光污染本身的趋避效应
- 判别预测 (Falsifier): 在人工遮蔽昆虫诱集效应的配对灯罩干预下，若脉冲率仍随光照上升，则抑制假说被证伪
- 泛化边界 (Generalizability): 跨 18 个独立林地样点与 3 个季节（样点与夜晚为随机效应，单物种固定，不外推至所有蝙蝠科）
"""
        errors, goal = validate_select_text(good_causal)
        self.assertEqual(goal, "causal")
        self.assertEqual(errors, [])

    def test_day_mode_intercepts_proxy_circularity_ndvi_and_cost(self) -> None:
        bad_ndvi = """## Question
goal_type: causal
- Predictor: NDVI-derived greenness anomaly index
- Outcome: NDVI-derived aboveground biomass product
- Construct: vegetation productivity response to greening
- Proxy: NDVI greenness vs NDVI biomass
- Alignment Gap: satellite saturation in dense canopies
- H_alt: soil moisture limitation drives biomass independently of canopy greenness
- Falsifier: ground-harvested biomass does not track greenness anomaly
- Generalizability: 24 grassland plots (random site effect)
"""
        errs, _ = validate_select_text(bad_ndvi)
        self.assertTrue(any("proxy-circularity" in e.lower() for e in errs), errs)

        bad_cost = """【研究问题】
目标类型: prediction
- 预测变量: 历史医疗支出评分
- 结果变量: 未来一年医疗支出总额
- 构念: 患者真实健康需求
- 代理: 医疗支出
- 错位边界: 存在就医可及性偏倚（Obermeyer 型）
- 样本外验证集: 留出 20% 医院患者
- 泛化边界: 12 家医院随机效应
"""
        errs_cost, _ = validate_select_text(bad_cost)
        self.assertTrue(any("proxy-circularity" in e.lower() for e in errs_cost), errs_cost)

    def test_day_mode_intercepts_pseudo_rival_strawman_hypothesis(self) -> None:
        bad_strawman_zh = """【研究问题】
目标类型: causal
- 自变量: 放牧强度（牲畜载畜量）
- 因变量: 样方草本生物量干重
- 构念: 放牧压力对草地生产力的影响
- 代理: 户均牲畜头数与样方刈割干重
- 错位边界: 载畜量未区分季节轮牧策略
- 竞争假说: 无效应
- 判别预测: 若高放牧区干重不低于围封区则证伪
- 泛化边界: 15 个草地样点（样点为随机效应）
"""
        errs_zh, _ = validate_select_text(bad_strawman_zh)
        self.assertTrue(any("pseudo-rival" in e.lower() or "strawman" in e.lower() for e in errs_zh), errs_zh)

        bad_strawman_en = """## Question
goal_type: intervention
- Predictor: camera-trap flash deterrence device
- Outcome: livestock predation events per household-month
- Construct: non-lethal predator deterrence efficacy
- Proxy: verified kill reports
- Alignment Gap: under-reporting of unverified losses
- H_alt: random noise
- Falsifier: paired control pastures show identical predation decline
- Generalizability: 20 pastures across 2 valleys (random pasture effect)
"""
        errs_en, _ = validate_select_text(bad_strawman_en)
        self.assertTrue(any("pseudo-rival" in e.lower() or "strawman" in e.lower() for e in errs_en), errs_en)

    def test_day_mode_intercepts_yarkoni_single_fixed_universal_claim(self) -> None:
        bad_yarkoni = """## Question
goal_type: causal
- Predictor: verbal overshadowing prompt
- Outcome: face recognition accuracy
- Construct: verbal interference with visual memory
- Proxy: lineup accuracy score
- Alignment Gap: lab task vs real eyewitness stress
- H_alt: response-criterion shift toward conservative guessing rather than memory degradation
- Falsifier: signal-detection d-prime remains unchanged while criterion c shifts
- Generalizability: We test 1 fixed stimulus video and establish a universal law that generalizes to all visual memory tasks.
"""
        errs, _ = validate_select_text(bad_yarkoni)
        self.assertTrue(any("yarkoni" in e.lower() for e in errs), errs)

    def test_day_mode_intercepts_verbose_strawman_and_allows_equivalence_or_autoreg(self) -> None:
        verbose_strawman = """## Question
goal_type: causal
- Predictor: experimental warming (+2C)
- Outcome: alpine meadow species richness
- Construct: thermal niche filtering
- Proxy: open-top chamber warming and plot richness
- Alignment Gap: chamber wind shelter artifact
- H_alt: There is no causal effect of experimental warming on alpine species richness across plots
- Falsifier: richness declines monotonically in warmed plots
- Generalizability: 30 plots across 3 mountains (random mountain effect)
"""
        errs_v, _ = validate_select_text(verbose_strawman)
        self.assertTrue(any("pseudo-rival" in e.lower() or "strawman" in e.lower() for e in errs_v), errs_v)

        good_equivalence = """## Question
goal_type: intervention
- Predictor: reduced-dose vaccine schedule
- Outcome: neutralizing antibody titer at 6 months
- Construct: clinical non-inferiority of dose sparing
- Proxy: geometric mean titer
- Alignment Gap: humoral titer excludes mucosal T-cell memory
- H_alt: Equivalence / SESOI bound (|delta| < 0.15 log10 titer) vs biological decay under shorter priming
- Falsifier: confidence interval crosses -0.15 non-inferiority margin
- Generalizability: 6 clinical sites (random site effect)
"""
        errs_eq, _ = validate_select_text(good_equivalence)
        self.assertEqual(errs_eq, [])

        good_autoreg = """## Question
goal_type: prediction
autoregressive: true (显式自回归预测)
- Predictor: baseline NDVI in spring (t0)
- Outcome: late-summer NDVI drought recovery (t1)
- Construct: seasonal canopy trajectory forecasting
- Proxy: MODIS 250m NDVI time series
- Alignment Gap: cloud contamination in monsoon peak
- Validation: held-out 2021-2025 drought years
- Generalizability: 120 watersheds (random watershed effect)
"""
        errs_ar, _ = validate_select_text(good_autoreg)
        self.assertEqual(errs_ar, [])

        bad_desc_causal = """## Question
goal_type: description
descriptive_exit: true
- Estimand: how grazing causes alpine meadow collapse
- Construct: meadow degradation
- Proxy: bare-ground fraction
- Alignment Gap: freeze-thaw bare patches vs trampling
- Generalizability: 20 meadows (random site effect)
"""
        errs_dc, _ = validate_select_text(bad_desc_causal)
        self.assertTrue(any("descriptive exit overclaim" in e.lower() for e in errs_dc), errs_dc)

    def test_unified_cli_dispatcher_select_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good_select.md"
            good_path.write_text(
                "## Question\n"
                "goal_type: description\n"
                "descriptive_exit: true\n"
                "- Estimand: baseline occupancy rate\n"
                "- Construct: species presence\n"
                "- Proxy: occupancy-modeled camera detections\n"
                "- Alignment Gap: imperfect detection under dense canopy\n"
                "- Generalizability: 40 camera stations (random site effect)\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, str(Q_SCRIPTS / "validate_question.py"), str(good_path), "--mode", "select"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
