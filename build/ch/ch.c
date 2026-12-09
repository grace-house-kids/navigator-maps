/*
 * Contraction hierarchy for Navigator's national backbone.
 *
 *   cc -O2 -o ch build/ch/ch.c && ./ch out/backbone/graph.bin out/backbone/ch_edges.bin
 *
 * Input:  graph.bin from build_data.py ('NAVG', version, nv, ne; i32 lat[nv], lon[nv]; u32 off[nv+1],
 *         target[ne], time[ne] (0.1 s), eseg[ne]).
 * Output: 'NAVC', version 1, nv, nedges; u32 rank[nv] (0 = contracted first, least important);
 *         then per edge (original edges first, then shortcuts):
 *           u32 from, u32 to, u32 weight (0.1 s), i32 a, i32 b
 *         original edge: a = original graph edge id, b = -1
 *         shortcut:      a, b = the two CH edges it replaces (from→mid, mid→to)
 *
 * Node order: lazy priority = edge difference + deleted neighbours (+ search-space depth), the usual
 * heuristics. Witness searches are bounded (settled-node limit), which can only add superfluous
 * shortcuts, never lose a shortest path.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct { uint32_t from, to, w; int32_t a, b; } Edge;
typedef struct { uint32_t *e; uint32_t n, cap; } List;          /* edge ids */

static Edge *E; static uint64_t nE = 0, capE = 0;
static List *out_, *in_;
static uint32_t nv;
static uint8_t *done;
static int32_t *depth, *delnb;
static uint32_t *rank;

static void lpush(List *l, uint32_t x) {
    if (l->n == l->cap) { l->cap = l->cap ? l->cap * 2 : 4; l->e = realloc(l->e, l->cap * sizeof(uint32_t)); }
    l->e[l->n++] = x;
}
static uint32_t add_edge(uint32_t f, uint32_t t, uint32_t w, int32_t a, int32_t b) {
    if (nE == capE) { capE = capE ? capE * 2 : 1 << 20; E = realloc(E, capE * sizeof(Edge)); if (!E) { perror("realloc"); exit(1); } }
    E[nE] = (Edge){f, t, w, a, b};
    lpush(&out_[f], (uint32_t)nE); lpush(&in_[t], (uint32_t)nE);
    return (uint32_t)nE++;
}

/* ---- binary heap of (key, node) ---- */
typedef struct { uint32_t *node; uint64_t *key; uint32_t n, cap; } Heap;
static void hpush(Heap *h, uint64_t k, uint32_t v) {
    if (h->n == h->cap) { h->cap = h->cap ? h->cap * 2 : 1024; h->node = realloc(h->node, h->cap * 4); h->key = realloc(h->key, h->cap * 8); }
    uint32_t i = h->n++;
    while (i) { uint32_t p = (i - 1) / 2; if (h->key[p] <= k) break; h->key[i] = h->key[p]; h->node[i] = h->node[p]; i = p; }
    h->key[i] = k; h->node[i] = v;
}
static uint32_t hpop(Heap *h, uint64_t *k) {
    uint32_t top = h->node[0]; *k = h->key[0];
    uint64_t lk = h->key[--h->n]; uint32_t lv = h->node[h->n]; uint32_t i = 0;
    for (;;) {
        uint32_t c = 2 * i + 1; if (c >= h->n) break;
        if (c + 1 < h->n && h->key[c + 1] < h->key[c]) c++;
        if (h->key[c] >= lk) break;
        h->key[i] = h->key[c]; h->node[i] = h->node[c]; i = c;
    }
    h->key[i] = lk; h->node[i] = lv; return top;
}

/* ---- witness search: shortest distances from s avoiding `skip`, up to maxw, settle limit ---- */
static uint32_t *wdist, *wstamp, stamp = 0;
static Heap wh;
static void witness(uint32_t s, uint32_t skip, uint32_t maxw, int limit) {
    stamp++; wh.n = 0;
    wdist[s] = 0; wstamp[s] = stamp; hpush(&wh, 0, s);
    int settled = 0;
    while (wh.n) {
        uint64_t k; uint32_t u = hpop(&wh, &k);
        if (k > wdist[u]) continue;
        if (k > maxw || ++settled > limit) break;
        List *L = &out_[u];
        for (uint32_t i = 0; i < L->n; i++) {
            Edge *e = &E[L->e[i]];
            uint32_t v = e->to;
            if (done[v] || v == skip) continue;
            uint32_t nd = (uint32_t)k + e->w;
            if (wstamp[v] != stamp || nd < wdist[v]) { wstamp[v] = stamp; wdist[v] = nd; hpush(&wh, nd, v); }
        }
    }
}
static uint32_t wget(uint32_t v) { return wstamp[v] == stamp ? wdist[v] : UINT32_MAX; }

/* Shortcuts needed to contract v (count only, or add them). Returns number of shortcuts. */
static int contract(uint32_t v, int doit, int limit) {
    int added = 0;
    List *I = &in_[v], *O = &out_[v];
    /* max outgoing weight, to bound the witness searches */
    uint32_t maxout = 0;
    for (uint32_t j = 0; j < O->n; j++) { Edge *e = &E[O->e[j]]; if (!done[e->to] && e->w > maxout) maxout = e->w; }
    for (uint32_t i = 0; i < I->n; i++) {
        uint32_t ei = I->e[i]; Edge in = E[ei];
        uint32_t u = in.from;
        if (done[u] || u == v) continue;
        witness(u, v, in.w + maxout, limit);
        for (uint32_t j = 0; j < O->n; j++) {
            uint32_t eo = O->e[j]; Edge out = E[eo];
            uint32_t w = out.to;
            if (done[w] || w == u || w == v) continue;
            uint32_t via = in.w + out.w;
            if (wget(w) <= via) continue;                       /* a witness path is as short */
            added++;
            if (doit) {
                /* keep only the best parallel shortcut u→w */
                List *L = &out_[u]; int replaced = 0;
                for (uint32_t k = 0; k < L->n; k++) {
                    Edge *x = &E[L->e[k]];
                    if (x->to == w && x->b != -1 && x->w > via) { x->w = via; x->a = (int32_t)ei; x->b = (int32_t)eo; replaced = 1; break; }
                }
                if (!replaced) add_edge(u, w, via, (int32_t)ei, (int32_t)eo);
                /* the witness distances of this search stay valid for the other outgoing edges */
            }
        }
    }
    return added;
}

static int degree_alive(List *L, int out) {
    int d = 0;
    for (uint32_t i = 0; i < L->n; i++) { Edge *e = &E[L->e[i]]; uint32_t x = out ? e->to : e->from; if (!done[x]) d++; }
    return d;
}
static int64_t priority(uint32_t v) {
    int sc = contract(v, 0, 60);
    int removed = degree_alive(&in_[v], 0) + degree_alive(&out_[v], 1);
    return (int64_t)(sc - removed) * 4 + (int64_t)delnb[v] * 2 + depth[v];
}

int main(int argc, char **argv) {
    if (argc != 3) { fprintf(stderr, "usage: ch graph.bin ch_edges.bin\n"); return 2; }
    FILE *f = fopen(argv[1], "rb"); if (!f) { perror(argv[1]); return 1; }
    char magic[4]; uint32_t ver, ne;
    if (fread(magic, 1, 4, f) != 4 || fread(&ver, 4, 1, f) != 1 || fread(&nv, 4, 1, f) != 1 || fread(&ne, 4, 1, f) != 1) return 1;
    fseek(f, 8L * nv, SEEK_CUR);                                   /* lat, lon */
    uint32_t *off = malloc(4 * (nv + 1)), *tgt = malloc(4 * (size_t)ne), *tim = malloc(4 * (size_t)ne);
    if (fread(off, 4, nv + 1, f) != nv + 1 || fread(tgt, 4, ne, f) != ne || fread(tim, 4, ne, f) != ne) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);
    out_ = calloc(nv, sizeof(List)); in_ = calloc(nv, sizeof(List));
    done = calloc(nv, 1); depth = calloc(nv, 4); delnb = calloc(nv, 4); rank = malloc(4 * nv);
    wdist = malloc(4 * nv); wstamp = calloc(nv, 4);
    for (uint32_t u = 0; u < nv; u++)
        for (uint32_t e = off[u]; e < off[u + 1]; e++)
            if (tgt[e] != u) add_edge(u, tgt[e], tim[e] ? tim[e] : 1, (int32_t)e, -1);
    uint64_t norig = nE;
    free(off); free(tgt); free(tim);
    fprintf(stderr, "%u vertices, %llu edges\n", nv, (unsigned long long)norig);

    /* initial priorities */
    Heap pq = {0};
    int64_t *prio = malloc(8 * nv);
    for (uint32_t v = 0; v < nv; v++) { prio[v] = priority(v); hpush(&pq, (uint64_t)(prio[v] + (1LL << 40)), v); }
    clock_t t0 = clock();
    uint32_t next = 0;
    while (pq.n) {
        uint64_t k; uint32_t v = hpop(&pq, &k);
        if (done[v]) continue;
        int64_t p = priority(v);                                  /* lazy update */
        if (pq.n && (uint64_t)(p + (1LL << 40)) > pq.key[0]) { hpush(&pq, (uint64_t)(p + (1LL << 40)), v); continue; }
        contract(v, 1, 500);
        done[v] = 1; rank[v] = next++;
        /* neighbours: deleted-neighbour count and depth */
        List *L = &out_[v];
        for (uint32_t i = 0; i < L->n; i++) { uint32_t w = E[L->e[i]].to; if (!done[w]) { delnb[w]++; if (depth[w] < depth[v] + 1) depth[w] = depth[v] + 1; } }
        L = &in_[v];
        for (uint32_t i = 0; i < L->n; i++) { uint32_t w = E[L->e[i]].from; if (!done[w]) { delnb[w]++; if (depth[w] < depth[v] + 1) depth[w] = depth[v] + 1; } }
        if (next % 100000 == 0)
            fprintf(stderr, "  contracted %u of %u, %llu shortcuts, %.0f s\n", next, nv, (unsigned long long)(nE - norig),
                    (double)(clock() - t0) / CLOCKS_PER_SEC);
    }
    fprintf(stderr, "done: %llu shortcuts in %.0f s\n", (unsigned long long)(nE - norig), (double)(clock() - t0) / CLOCKS_PER_SEC);

    FILE *o = fopen(argv[2], "wb"); if (!o) { perror(argv[2]); return 1; }
    uint32_t v1 = 1, n32 = (uint32_t)nE;
    fwrite("NAVC", 1, 4, o); fwrite(&v1, 4, 1, o); fwrite(&nv, 4, 1, o); fwrite(&n32, 4, 1, o);
    fwrite(rank, 4, nv, o);
    fwrite(E, sizeof(Edge), nE, o);
    fclose(o);
    return 0;
}
