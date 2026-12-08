from __future__ import annotations

import copy

import numpy as np
import pytest

from recommender.synth import logs as platform_logs
from recommender.synth.adaptive import Session, feedback
from recommender.synth.calibrate import stats, within_user_auc
from recommender.synth.learn import ADS_REASON, EXTRA, TASTE_REASON, Scenario, train
from recommender.synth.world import appeal, calibrate_shifts, make_users, make_world, reason, utility

N_ITEMS, N_USERS = 400, 600


@pytest.fixture(scope="module")
def toy():
    """Маленький мир: 4 кластера игр, игроки по историям внутри одного кластера."""
    rng = np.random.default_rng(0)
    centers = rng.standard_normal((4, 16))
    cluster = rng.integers(0, 4, N_ITEMS)
    vectors = centers[cluster] + 0.3 * rng.standard_normal((N_ITEMS, 16))
    genres = [["puzzles"] if c % 2 else ["action"] for c in cluster]
    world = make_world(vectors, rng.standard_normal(N_ITEMS), rng.random(N_ITEMS), np.arange(N_ITEMS), genres, seed=0)
    histories = [rng.choice(np.flatnonzero(cluster == rng.integers(0, 4)), 10) for _ in range(N_USERS)]
    users = make_users(world, histories, [genres[h[0]] for h in histories], seed=0)
    calibrate_shifts(world, users)
    return world, users


def test_calibrated_base_rates(toy):
    world, users = toy
    rng = np.random.default_rng(3)
    u, i = rng.integers(0, N_USERS, 50000), rng.integers(0, N_ITEMS, 50000)
    assert abs((utility(world, users, u, i) > 0).mean() - world.params.like_rate_random) < 0.02
    assert abs((appeal(world, users, u, i) > 0).mean() - world.params.interest_rate_random) < 0.02


def test_logs_only_played_have_outcomes(toy):
    world, users = toy
    logs = platform_logs.generate(world, users, impressions=20, random_share=0.1, reason_share=1.0)
    played = logs.clicked == 1
    assert len(logs) == N_USERS * 20
    assert (logs.liked[~played] == -1).all() and set(np.unique(logs.liked[played])) <= {0, 1}
    assert (logs.reason[logs.liked != 0] == -1).all()  # причину спрашивают только у отказов
    assert (logs.stars[~played] == 0).all()
    assert 0.05 < logs.random.mean() < 0.15
    s = stats(world, users, logs)
    assert 0 < s["доля «интересно» на главной"] < 1


def test_within_user_auc():
    user = np.array([0, 0, 0, 1, 1])
    assert within_user_auc(user, np.array([3, 1, 2, 5, 1]), np.array([1, 0, 0, 1, 0])) == 1.0
    assert within_user_auc(user, np.array([1, 3, 2, 1, 5]), np.array([1, 0, 0, 1, 0])) == 0.0


def test_reason_is_worst_component_when_honest(toy):
    world, users = toy
    u, i = np.zeros(200, int), np.arange(200)
    why = reason(world, users, u, i, honesty=1.0)
    assert why.min() >= 0 and why.max() <= 4


def test_feedback_mapping(toy):
    world, users = toy
    rich = Scenario("t", outcome=True, telemetry=True, reasons=True, immediate=True, stars=True)
    model, _ = train(world, users, platform_logs.generate(world, users, impressions=20), rich, epochs=5)
    played = {"liked": 0, "minutes": 1.0, "quit30": True, "stars": 1}
    assert feedback(Scenario("клики"), model, True, None, -1)[:2] == (1.0, 1.0)
    label, weight, mask = feedback(rich, model, False, None, -1)  # пролистал — слабое «нет», только вкус
    assert (label, weight, list(mask)) == (0.0, 0.3, [True, True, False, False])
    label, _, mask = feedback(rich, model, True, played, ADS_REASON)
    assert label < 0.5 and list(mask) == [False, True, True, False]  # «реклама» учит строгость и рекламу
    assert list(feedback(rich, model, True, played, TASTE_REASON)[2]) == [True] * 4


def test_play_model_reads_minutes_and_stars(toy):
    world, users = toy
    logs = platform_logs.generate(world, users, impressions=40, rate_base=0.5)
    model, _ = train(world, users, logs, Scenario("t", outcome=True, stars=True), epochs=5)
    assert model.like_from_play(60.0, False) > model.like_from_play(1.0, True)
    assert model.like_from_play(5.0, False, stars=5) > model.like_from_play(5.0, False, stars=1)


def test_training_learns_quality(toy):
    world, users = toy
    logs = platform_logs.generate(world, users, impressions=40, random_share=0.2)
    model, theta = train(world, users, logs, Scenario("t", outcome=True, telemetry=True), epochs=60)
    assert theta.shape == (N_USERS, world.public_taste.shape[1] + EXTRA)
    assert np.corrcoef(model.item_bias, world.quality)[0, 1] > 0.3
    assert model.global_w[0] < 0  # реклама мешает


def test_session_learns_with_true_vectors(toy):
    """С истинными векторами игр обновление профиля должно поднимать долю понравившихся."""
    world, users = toy
    logs = platform_logs.generate(world, users, impressions=20)
    model, _ = train(world, users, logs, Scenario("t", outcome=True), epochs=20)
    oracle = copy.copy(model)
    dim = world.taste.shape[1]
    oracle.item_vec = world.taste * (world.params.taste_weight / world.taste_scale)
    oracle._x = None
    oracle.genre_mean = {}
    oracle.personal_mean = np.zeros(dim + EXTRA)
    oracle.personal_cov = np.diag([1 / dim] * dim + [0.01] * EXTRA)
    rng = np.random.default_rng(0)
    rates = {}
    for update in (True, False):
        hits = []
        for k in range(150):
            sess = Session(oracle, world, [], float(users.mobile[k]), rng)
            for _ in range(15):
                item, _ = sess.next("greedy")
                u, i = np.array([k]), np.array([item])
                liked = bool(utility(world, users, u, i, noise=False)[0] > 0)
                hits.append(liked)
                if update:
                    sess.update(item, float(liked))
        rates[update] = np.mean(hits)
    assert rates[True] > rates[False]


def test_common_noise_is_paired_and_standard(toy):
    from recommender.synth.world import pair_noise

    world, users = toy
    a = pair_noise(np.arange(50000), np.arange(50000) % 97, 1)
    assert abs(a.mean()) < 0.02 and abs(a.std() - 1) < 0.02
    sub = users.subset(np.array([5, 7]))
    u, i = np.array([0, 1]), np.array([3, 3])
    same = utility(world, sub, u, i, common=True)
    full = utility(world, users, np.array([5, 7]), i, common=True)
    np.testing.assert_allclose(same, full)  # подвыборка — те же игроки, то же «настроение»
    np.testing.assert_allclose(same, utility(world, sub, u, i, common=True))
