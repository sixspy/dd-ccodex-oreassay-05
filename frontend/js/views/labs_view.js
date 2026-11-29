window.OALabs = {
  props: ["refreshKey"],
  data() {
    return {
      rows: [], err: "", msg: "", loading: false, filter: "",
      detail: null, detailErr: "",
    };
  },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    busyCount() { return this.rows.filter((r) => r.occupant).length; },
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.labs(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    async open(row) {
      this.detailErr = "";
      try {
        this.detail = await OAApi.labOccupation(row.id);
        this.detail.bench = row;
      } catch (e) { this.detailErr = e.message; this.detail = null; }
    },
    async doAcquire(row) {
      this.msg = ""; this.err = "";
      try {
        await OAApi.labAcquire(row.id, "当班正式占台");
        this.msg = `${row.code} 正式占台成功`;
        await this.load(); await this.open(row);
      } catch (e) { this.err = e.message; }
    },
    async doIntent(row) {
      this.msg = ""; this.err = "";
      try {
        await OAApi.labAcquireIntent(row.id, "争用待台");
        this.msg = `${row.code} 争用意图已落影子草案`;
        await this.load(); await this.open(row);
      } catch (e) { this.err = e.message; }
    },
    async doPromote(row) {
      this.msg = ""; this.err = "";
      try {
        await OAApi.labPromote(row.id, "锁胜升正");
        this.msg = `${row.code} 影子草案升正`;
        await this.load(); await this.open(row);
      } catch (e) { this.err = e.message; }
    },
    async doRelease(row) {
      this.msg = ""; this.err = "";
      try {
        await OAApi.labRelease(row.id, "交班释放");
        this.msg = `${row.code} 台位已释放`;
        await this.load(); await this.open(row);
      } catch (e) { this.err = e.message; }
    },
    rowClass(row) {
      if (row.occupant) return "row-warn";
      return "";
    }
  },
  template: `
  <div class="view-labs">
    <div class="view-head">
      <h2 class="section-title">化验台占锁台</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg ok" v-if="msg">{{ msg }}</div>
    <p class="hint">在占台位 {{ busyCount }} / {{ rows.length }} · 同台同时只允一会话正式占台</p>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>name</th><th>location</th><th>instrument</th><th>在检</th><th>当班占台</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.name }}</td><td>{{ row.location }}</td><td>{{ row.instrument }}</td>
            <td>{{ row.running_assays }}</td>
            <td><span class="badge" v-if="row.occupant">{{ row.occupant }}</span><span class="muted" v-else>空闲</span></td>
            <td>
              <button type="button" class="btn ghost" @click="doAcquire(row)">正式占台</button>
              <button type="button" class="btn ghost" @click="doIntent(row)">争用意图</button>
              <button type="button" class="btn ghost" @click="open(row)">对账</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/labs</p>
    </div>

    <div class="msg err" v-if="detailErr">{{ detailErr }}</div>
    <section class="panel" v-if="detail">
      <h3>{{ detail.bench_code }} 台位对账 · {{ detail.resource_key }}</h3>
      <p class="muted">正式占台区：<span class="badge" v-for="a in detail.active" :key="a.holder">{{ a.holder }}</span><span class="muted" v-if="!detail.active.length">零占</span></p>
      <p class="muted">影子占台草案 {{ detail.shadow.length }} 条 · 争用痕 {{ detail.contention_traces.length }} 条</p>
      <div class="actions">
        <button type="button" class="btn ghost" @click="doPromote(detail.bench)">影子升正</button>
        <button type="button" class="btn ghost" @click="doRelease(detail.bench)">交班释放</button>
      </div>
      <h3>锁事件</h3>
      <table class="data-table">
        <thead><tr><th>action</th><th>holder</th><th>reason</th></tr></thead>
        <tbody>
          <tr v-for="e in detail.lock_events" :key="e.id" :class="e.action==='contend' ? 'row-bad' : (e.action==='acquire' ? 'row-warn' : '')">
            <td>{{ e.action }}</td><td>{{ e.holder }}</td><td>{{ e.reason }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="panel help">
      <h3>台位专席口径</h3>
      <p>同一台位同时只允一会话正式占台；第二路整笔拒写，正式占台册零增并回滚。</p>
      <p>争用意图只落影子占台草案，待锁胜后原子升正；败占只留争用痕，不写成功占台。</p>
      <p>交班须附锁事件列表；台位锁与跑次独占不得拆分绕过。</p>
    </section>
  </div>`
};
