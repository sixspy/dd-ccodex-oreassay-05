window.OADashboard = {
  props: ["refreshKey"],
  data() { return { d: null, err: "" }; },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      try { this.d = await OAApi.dashboard(); this.err = ""; }
      catch (e) { this.err = e.message; }
    }
  },
  template: `
  <div class="view-dashboard">
    <h2 class="section-title">扣湿吨账交割总览</h2>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="grid-cards" v-if="d">
      <div class="stat" v-for="(v,k) in statMap" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div>
    </div>
    <div class="panel" v-if="d">
      <h3>业务骨架</h3>
      <p>{{ d.skeleton }}</p>
      <h3>H3 备择写路径</h3>
      <ul><li v-for="(h,i) in d.h3_candidates" :key="i">{{ h }}</li></ul>
      <h3>化验台占锁对账</h3>
      <div class="msg err" v-if="!d.bench_occupancy.all_clear">
        台位冲突 {{ d.bench_conflicts }} 台 · {{ d.bench_occupancy.conflict_keys.join("、") }}
      </div>
      <div class="msg ok" v-else>台位占锁无冲突</div>
      <table class="data-table">
        <thead><tr><th>bench</th><th>formal_holder</th><th>shadow</th><th>contend</th></tr></thead>
        <tbody>
          <tr v-for="b in d.bench_occupancy.benches" :key="b.bench_code" :class="b.conflict ? 'row-bad' : (b.holder ? 'row-warn' : '')">
            <td>{{ b.bench_code }}</td>
            <td>{{ b.holder || "—" }}</td>
            <td>{{ b.shadow_intents }}</td>
            <td>{{ b.contend_traces }}</td>
          </tr>
        </tbody>
      </table>
      <h3>矿批状态分布</h3>
      <div class="grid-cards">
        <div class="stat" v-for="(v,k) in d.lots_by_status" :key="k">
          <div class="k">{{ k }}</div><div class="v">{{ v }}</div>
        </div>
      </div>
    </div>
  </div>`,
  computed: {
    statMap() {
      if (!this.d) return {};
      const d = this.d;
      return {
        "矿山": d.mines,
        "矿批": d.ore_lots,
        "已封样": d.samples_sealed,
        "待封样": d.samples_draft,
        "正式证": d.official_grade_certs,
        "扣湿锁定": d.moisture_locked,
        "交割回写": d.settle_posted,
        "发运放行": d.ship_released,
        "在检批次": d.assay_running,
        "开放退样": d.open_rejects,
        "化验台": d.lab_benches,
        "台位冲突": d.bench_conflicts,
      };
    },
  },
};
