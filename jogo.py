import tkinter as tk
from tkinter import ttk, messagebox
import threading
import queue
import time
import random

# ==============================
# 1. CONFIGURAÇÕES GLOBAIS
# ==============================

TEMPO_BASE_TAREFA = 2.0        # Tempo para processar um item (s)
CUSTO_ATENDENTE = 100.0        # Salário fixo por atendente por dia
CUSTO_CONTRATACAO = CUSTO_ATENDENTE * 0.5
LUCRO_PEDIDO = 20.0            # Dinheiro ganho por pedido atendido
MULTA_PERDA = 50.0             # Multa se cliente desistir por esperar demais
LIMITE_TEMPO_ESPERA = 10.0     # Tempo máximo (s) que cliente aceita esperar
DURACAO_DIA_SEGUNDOS = 30      # Duração do expediente (s)
MAX_ATENDENTES = 10            # Limite máximo "contratável"
LIMITE_FILA_CLIENTES = 15      # Limite de fila visível / carga máxima da loja
PESO_ABANDONO_FECHAMENTO = 5   # Quanto cada cliente largado no fechamento derruba reputação
CUSTO_OCIOSIDADE_FATOR = 0.1   # Quanto custa cada "tick" de ociosidade acumulada


# ==============================
# 2. LÓGICA DA CONFEITARIA (BACKEND)
# ==============================

class Confeitaria:
    def __init__(self, app):
        self.app = app
        self.dinheiro = 500.0
        self.nivel = 1
        self.dia = 0

        self.num_atendentes = 1
        self.total_atendentes_disponiveis = 1  # threads já criadas historicamente

        self.fila_pedidos = queue.Queue()

        self.atendentes_threads = []
        self.lock_dinheiro = threading.Lock()
        self.game_running = True

        self.clientes_atendidos_dia = 0
        self.clientes_perdidos_dia = 0  # clientes que estouraram tempo de espera > LIMITE_TEMPO_ESPERA
        self.clientes_abandonados_fim_dia = 0  # clientes que sobraram na fila quando fechou
        self.ociosidade_acumulada = 0.0  # soma de ociosidade dos atendentes durante o dia

        # canal thread -> UI
        self.event_queue = queue.Queue()

        self._iniciar_primeiro_atendente()

    def _iniciar_primeiro_atendente(self):
        t = threading.Thread(
            target=self._loop_atendente,
            args=(1,),
            daemon=True
        )
        self.atendentes_threads.append(t)
        t.start()

    def contratar(self):
        with self.lock_dinheiro:
            if self.num_atendentes >= MAX_ATENDENTES:
                self.event_queue.put({"type": "log", "message": "🚫 Limite máximo de atendentes atingido."})
                return False

            if self.dinheiro < CUSTO_CONTRATACAO:
                self.event_queue.put({"type": "log", "message": "🚨 DINHEIRO INSUFICIENTE para contratar."})
                return False

            self.dinheiro -= CUSTO_CONTRATACAO
            self.num_atendentes += 1
            self.event_queue.put({"type": "log", "message": "💰 CONTRATADO! Novo atendente. Mais paralelismo!"})

            # se ainda não temos thread viva pra esse id, criamos
            if self.total_atendentes_disponiveis < self.num_atendentes:
                self.total_atendentes_disponiveis += 1
                novo_id = self.total_atendentes_disponiveis

                t = threading.Thread(
                    target=self._loop_atendente,
                    args=(novo_id,),
                    daemon=True
                )
                self.atendentes_threads.append(t)
                t.start()

            self.event_queue.put({"type": "update_ui"})
            return True

    def demitir(self):
        if self.num_atendentes > 1:
            self.num_atendentes -= 1
            self.event_queue.put({"type": "log", "message": "📉 DEMITIDO! Reduzindo custo fixo diário."})
            self.event_queue.put({"type": "update_ui"})
            return True
        else:
            self.event_queue.put({"type": "log", "message": "❌ Não pode demitir o último atendente!"})
            return False

    def _loop_atendente(self, id_atendente):
        while self.game_running:
            # se este atendente está fora do range atual de ativos, ele está "demitido"/inativo
            if id_atendente > self.num_atendentes:
                # avisa UI que ele não está trabalhando
                self.event_queue.put({
                    "type": "atendente_status",
                    "id": id_atendente,
                    "status": "ocioso"
                })
                time.sleep(0.5)
                continue

            try:
                pedido = self.fila_pedidos.get(timeout=0.1)

                tempo_processamento = TEMPO_BASE_TAREFA * pedido['dificuldade']
                start_proc = time.time()

                # log
                self.event_queue.put({
                    "type": "log",
                    "message": f"🧑‍🍳 Atendente {id_atendente} pegou o P. {pedido['id']}."
                })

                # atendente marcado como ocupado na UI
                self.event_queue.put({
                    "type": "atendente_status",
                    "id": id_atendente,
                    "status": "ocupado",
                    "pedido_id": pedido['id'],
                    "duracao": tempo_processamento,
                    "start_time": start_proc
                })

                # pedido entra em atendimento
                self.event_queue.put({
                    "type": "pedido_status",
                    "pedido_id": pedido['id'],
                    "status": "atendendo",
                    "atendente": id_atendente
                })

                # simula trabalho real
                time.sleep(tempo_processamento)

                tempo_total = time.time() - pedido['hora_chegada']

                with self.lock_dinheiro:
                    if tempo_total > LIMITE_TEMPO_ESPERA:
                        # Cliente desistiu por demora -> multa e cliente_perdido
                        self.dinheiro -= MULTA_PERDA
                        self.clientes_perdidos_dia += 1
                        self.event_queue.put({
                            "type": "log",
                            "message": f"❌ P. {pedido['id']} PERDIDO ({tempo_total:.1f}s)! Multa de R${MULTA_PERDA:.0f}."
                        })
                        sucesso = False
                        reputacao_delta = -10
                    else:
                        # Cliente feliz
                        self.dinheiro += LUCRO_PEDIDO
                        self.clientes_atendidos_dia += 1
                        self.event_queue.put({
                            "type": "log",
                            "message": f"✅ P. {pedido['id']} ATENDIDO ({tempo_total:.1f}s). Lucro de R${LUCRO_PEDIDO:.0f}."
                        })
                        sucesso = True
                        if tempo_total < LIMITE_TEMPO_ESPERA * 0.5:
                            reputacao_delta = +5
                        else:
                            reputacao_delta = +1

                # fim do pedido -> atualizar UI do card do cliente
                self.event_queue.put({
                    "type": "pedido_status",
                    "pedido_id": pedido['id'],
                    "status": "finalizado",
                    "sucesso": sucesso,
                    "tempo_total": tempo_total,
                    "reputacao_delta": reputacao_delta
                })

                self.fila_pedidos.task_done()

                # atualiza UI geral (dinheiro etc.)
                self.event_queue.put({"type": "update_ui"})

                # atendente livre de novo
                self.event_queue.put({
                    "type": "atendente_status",
                    "id": id_atendente,
                    "status": "ocioso"
                })

            except queue.Empty:
                # sem pedidos -> ocioso
                self.event_queue.put({
                    "type": "atendente_status",
                    "id": id_atendente,
                    "status": "ocioso"
                })
                time.sleep(0.05)

            except Exception as e:
                # algum erro estranho
                self.event_queue.put({
                    "type": "log",
                    "message": f"ERRO crítico no Atendente {id_atendente}: {e}"
                })
                self.event_queue.put({
                    "type": "atendente_status",
                    "id": id_atendente,
                    "status": "falha"
                })
                time.sleep(1)


# ==============================
# 3. INTERFACE / FRONTEND
# ==============================

class GameApp(tk.Frame):
    def __init__(self, master=None):
        super().__init__(master)
        self.master = master
        self.master.title("Confeitaria Distribuída Tycoon - Versão Didática")
        self.master.geometry("1250x750")
        self.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.confeitaria = Confeitaria(self)

        # controle de tempo do dia
        self.dia_atual_start_time = 0
        self.game_loop_id = None

        # humor / reputação da loja
        self.reputacao_dia = 80  # começa bem, 0..100

        # dicionários visuais
        self.fila_cards = {}         # pedido_id -> dados visuais
        self.atendente_cards = {}    # atendente_id -> dados visuais

        # status vivo dos atendentes (pra medir ociosidade)
        # atendente_status[a_id] = "ocupado" ou "ocioso" etc
        self.atendente_status = {}

        self._configurar_estilos()
        self.create_widgets()

        self.confeitaria.game_running = True
        self.start_game()

        # processa eventos do backend periodicamente
        self.master.after(50, self._process_confeitaria_events)

    def _configurar_estilos(self):
        style = ttk.Style()
        style.configure("Processando.TFrame", background="#FFF3CD")  # amarelo
        style.configure("OK.TFrame", background="#D4EDDA")           # verde
        style.configure("Falhou.TFrame", background="#F8D7DA")       # vermelho
        style.configure("FilaCard.TFrame", background="#EEEEEE")
        style.configure("AtendenteCard.TFrame", background="#EAF2FF")

    def create_widgets(self):
        # NOVO LAYOUT:
        # row=0 -> controles fixos contratar/demitir
        # row=1 -> status geral (col 0) + atendentes (col 1)
        # row=2 -> fila (col 0) + log (col 1)
        # row=3 -> resumo humano (colspan=2)

        self.grid_columnconfigure(0, weight=1, minsize=380)
        self.grid_columnconfigure(1, weight=2, minsize=600)

        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # -----------------
        # LINHA 0: CONTROLES FIXOS
        # -----------------
        top_controls_frame = ttk.LabelFrame(
            self,
            text="Gerenciamento de Recursos (Custo)",
            padding="10"
        )
        top_controls_frame.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=5, padx=5)

        ttk.Label(
            top_controls_frame,
            text=f"Custo Contratar: R${CUSTO_CONTRATACAO:.0f} | Salário Diário/Atendente: R${CUSTO_ATENDENTE:.0f}"
        ).grid(row=0, column=0, columnspan=2, sticky="w")

        btn_contratar = ttk.Button(
            top_controls_frame,
            text="📈 Contratar (Aumentar Paralelismo)",
            command=self.confeitaria.contratar
        )
        btn_contratar.grid(row=1, column=0, sticky="ew", pady=5, padx=5)

        btn_demitir = ttk.Button(
            top_controls_frame,
            text="📉 Demitir (Diminuir Custos Fixos)",
            command=self.confeitaria.demitir
        )
        btn_demitir.grid(row=1, column=1, sticky="ew", pady=5, padx=5)

        top_controls_frame.grid_columnconfigure(0, weight=1)
        top_controls_frame.grid_columnconfigure(1, weight=1)

        # -----------------
        # LINHA 1 COL ESQ: STATUS GERAL
        # -----------------
        status_frame = ttk.LabelFrame(self, text="Status Geral da Confeitaria", padding="10")
        status_frame.grid(row=1, column=0, sticky="nsew", pady=5, padx=5)
        status_frame.grid_columnconfigure(0, weight=1)
        status_frame.grid_columnconfigure(1, weight=1)

        self.lbl_dinheiro = ttk.Label(status_frame, text="", font=('Arial', 16, 'bold'))
        self.lbl_dinheiro.grid(row=0, column=0, columnspan=2, sticky="w", pady=5)

        self.lbl_dia = ttk.Label(status_frame, text="", font=('Arial', 12))
        self.lbl_dia.grid(row=1, column=0, sticky="w", padx=5, pady=2)

        self.lbl_nivel = ttk.Label(status_frame, text="", font=('Arial', 12))
        self.lbl_nivel.grid(row=1, column=1, sticky="e", padx=5, pady=2)

        self.lbl_atendentes = ttk.Label(status_frame, text="", font=('Arial', 10))
        self.lbl_atendentes.grid(row=2, column=0, columnspan=2, sticky="w", padx=5, pady=2)

        self.lbl_fila = ttk.Label(status_frame, text="", font=('Arial', 10))
        self.lbl_fila.grid(row=3, column=0, columnspan=2, sticky="w", padx=5, pady=2)

        self.lbl_clientes_dia = ttk.Label(status_frame, text="", font=('Arial', 10))
        self.lbl_clientes_dia.grid(row=4, column=0, columnspan=2, sticky="w", padx=5, pady=2)

        self.lbl_reputacao = ttk.Label(status_frame, text="Reputação: 80/100 😀", font=('Arial', 10, 'bold'))
        self.lbl_reputacao.grid(row=5, column=0, columnspan=2, sticky="w", padx=5, pady=2)

        ttk.Separator(status_frame, orient='horizontal').grid(
            row=6, column=0, columnspan=2, sticky="ew", pady=5
        )

        self.lbl_medidor_titulo = ttk.Label(
            status_frame,
            text="MEDIDOR DE SOBRECARGA (Concorrência/Paralelismo)",
            font=('Arial', 10, 'bold')
        )
        self.lbl_medidor_titulo.grid(row=7, column=0, columnspan=2, pady=5)

        self.lbl_sobrecarga = ttk.Label(
            status_frame,
            text="OK",
            font=('Arial', 16, 'bold'),
            foreground="green",
            background="#EFEFEF",
            anchor="center"
        )
        self.lbl_sobrecarga.grid(row=8, column=0, columnspan=2, pady=5, sticky="ew")

        self.lbl_tempo = ttk.Label(
            status_frame,
            text="Tempo Restante: --:--",
            font=('Arial', 12, 'italic')
        )
        self.lbl_tempo.grid(row=9, column=0, columnspan=2, pady=10)

        # -----------------
        # LINHA 1 COL DIR: ATENDENTES (COM SCROLL)
        # -----------------
        atendentes_outer = ttk.LabelFrame(
            self,
            text="Atendentes (Paralelismo em tempo real)",
            padding="5"
        )
        atendentes_outer.grid(row=1, column=1, sticky="nsew", pady=5, padx=5)

        atendentes_outer.grid_rowconfigure(0, weight=1)
        atendentes_outer.grid_columnconfigure(0, weight=1)

        self.atendentes_canvas = tk.Canvas(atendentes_outer)
        self.atendentes_canvas.grid(row=0, column=0, sticky="nsew")

        atendentes_scroll = ttk.Scrollbar(
            atendentes_outer,
            orient="vertical",
            command=self.atendentes_canvas.yview
        )
        atendentes_scroll.grid(row=0, column=1, sticky="ns")
        self.atendentes_canvas.configure(yscrollcommand=atendentes_scroll.set)

        # frame interno real onde os cards dos atendentes moram
        self.atendentes_inner_frame = ttk.Frame(self.atendentes_canvas)
        self.atendentes_canvas.create_window(
            (0, 0),
            window=self.atendentes_inner_frame,
            anchor="nw"
        )

        # limita altura visual dos atendentes pra não quebrar layout
        atendentes_outer.configure(height=250)
        atendentes_outer.grid_propagate(False)

        # atualizar área rolável quando conteúdo mudar
        def _on_configure(event):
            self.atendentes_canvas.configure(
                scrollregion=self.atendentes_canvas.bbox("all")
            )
        self.atendentes_inner_frame.bind("<Configure>", _on_configure)

        # -----------------
        # LINHA 2 COL ESQ: FILA DE CLIENTES
        # -----------------
        self.fila_frame = ttk.LabelFrame(
            self,
            text="Fila de Clientes (Concorrência / Esperando Atendimento)",
            padding="10"
        )
        self.fila_frame.grid(row=2, column=0, sticky="nsew", pady=5, padx=5)

        # -----------------
        # LINHA 2 COL DIR: LOG
        # -----------------
        log_frame = ttk.LabelFrame(
            self,
            text="Log de Eventos (Passo a passo do sistema)",
            padding="10"
        )
        log_frame.grid(row=2, column=1, sticky="nsew", pady=5, padx=5)
        log_frame.grid_rowconfigure(0, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_frame,
            height=10,
            width=50,
            state=tk.DISABLED,
            wrap=tk.WORD
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text['yscrollcommand'] = log_scroll.set

        # -----------------
        # LINHA 3: RESUMO HUMANO
        # -----------------
        self.resumo_frame = ttk.LabelFrame(
            self,
            text="Situação Agora (Tradução para Humano / Gestor)",
            padding="10"
        )
        self.resumo_frame.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=5, padx=5)

        self.lbl_resumo_texto = ttk.Label(
            self.resumo_frame,
            text="",
            justify="left",
            font=('Arial', 11)
        )
        self.lbl_resumo_texto.pack(anchor='w', fill='x')

        self.update_status()

    # -------------------------------------------------
    # LOG VISUAL
    # -------------------------------------------------
    def log(self, message):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{time.strftime('%H:%M:%S')}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    # -------------------------------------------------
    # ATENDENTES
    # -------------------------------------------------
    def _ensure_atendente_card(self, atendente_id):
        """Garante que existe um cartão visual para esse atendente_id."""
        if atendente_id in self.atendente_cards:
            return

        card = ttk.Frame(
            self.atendentes_inner_frame,
            style="AtendenteCard.TFrame",
            borderwidth=2,
            relief="ridge",
            padding=5
        )

        lbl_nome = ttk.Label(
            card,
            text=f"Atendente {atendente_id} 🧑‍🍳",
            font=('Arial', 10, 'bold')
        )
        lbl_nome.pack(anchor='w')

        lbl_status = ttk.Label(
            card,
            text="Status: Ocioso",
            foreground="blue"
        )
        lbl_status.pack(anchor='w')

        bar = ttk.Progressbar(
            card,
            length=200,
            mode='determinate',
            maximum=100
        )
        bar.pack(anchor='w', pady=5)

        self.atendente_cards[atendente_id] = {
            "frame": card,
            "lbl_status": lbl_status,
            "bar": bar,
            "progress_start": None,
            "progress_dur": None,
            "visible": False
        }

    def _sync_atendentes_visiveis(self):
        """
        Mostra só os atendentes ativos (1..num_atendentes).
        Se foi demitido, some visualmente.
        """
        ativos = self.confeitaria.num_atendentes

        # garante que temos cards criados pelo menos até total_atendentes_disponiveis
        for a_id in range(1, self.confeitaria.total_atendentes_disponiveis + 1):
            self._ensure_atendente_card(a_id)

        # exibir/esconder de acordo com ativos
        for a_id, cardinfo in self.atendente_cards.items():
            frame = cardinfo["frame"]
            if a_id <= ativos:
                if not cardinfo["visible"]:
                    frame.pack(fill='x', pady=3)
                    cardinfo["visible"] = True
            else:
                if cardinfo["visible"]:
                    frame.pack_forget()
                    cardinfo["visible"] = False

    def _update_atendente_card_from_event(self, event):
        """
        Atualiza visualmente status do atendente (ocupado / ocioso / falha)
        e atualiza barra de progresso se ocupado.
        """
        a_id = event["id"]
        self._ensure_atendente_card(a_id)
        self._sync_atendentes_visiveis()

        card = self.atendente_cards[a_id]
        status = event["status"]
        self.atendente_status[a_id] = status  # salva status pra medir ociosidade depois

        if status == "ocupado":
            pedido_id = event.get("pedido_id", "?")
            duracao = event.get("duracao", 1.0)
            start_time = event.get("start_time", time.time())

            card["lbl_status"].config(
                text=f"Status: Atendendo cliente {pedido_id}",
                foreground="green"
            )
            card["progress_start"] = start_time
            card["progress_dur"] = duracao
            card["bar"]["value"] = 0

        elif status == "ocioso":
            card["lbl_status"].config(
                text="Status: Ocioso",
                foreground="blue"
            )
            card["bar"]["value"] = 0
            card["progress_start"] = None
            card["progress_dur"] = None

        elif status == "falha":
            card["lbl_status"].config(
                text="Status: FALHA ⚠",
                foreground="red"
            )

    def _tick_atendente_progressbars(self):
        now = time.time()
        for a_id, card in self.atendente_cards.items():
            if card["visible"] and card["progress_start"] is not None:
                elapsed = now - card["progress_start"]
                dur = card["progress_dur"] if card["progress_dur"] else 1.0
                pct = min(100, (elapsed / dur) * 100)
                card["bar"]["value"] = pct
            else:
                card["bar"]["value"] = 0

    # -------------------------------------------------
    # FILA DE CLIENTES
    # -------------------------------------------------
    def _criar_card_cliente(self, pedido):
        card = ttk.Frame(
            self.fila_frame,
            style="FilaCard.TFrame",
            borderwidth=2,
            relief="ridge",
            padding=5
        )
        card.pack(fill='x', pady=3)

        lbl_title = ttk.Label(
            card,
            text=f"Cliente {pedido['id']} 🧁",
            font=('Arial', 10, 'bold')
        )
        lbl_title.pack(anchor='w')

        lbl_diff = ttk.Label(
            card,
            text=f"Dificuldade x{pedido['dificuldade']:.1f}"
        )
        lbl_diff.pack(anchor='w')

        lbl_wait = ttk.Label(
            card,
            text="Esperando há 0.0s"
        )
        lbl_wait.pack(anchor='w')

        self.fila_cards[pedido['id']] = {
            "frame": card,
            "lbl_wait": lbl_wait,
            "start_time": pedido['hora_chegada'],
            "status": "esperando"
        }

    def _update_cards_espera(self):
        now = time.time()
        for pid, info in list(self.fila_cards.items()):
            if info["status"] in ("esperando", "atendendo"):
                espera = now - info["start_time"]
                info["lbl_wait"].config(text=f"Esperando há {espera:.1f}s")

    def _atualizar_card_pedido_from_event(self, event):
        """
        Evento vindo do backend:
        - 'atendendo' -> fica amarelo
        - 'finalizado' -> fica verde/vermelho e some depois
        """
        pid = event["pedido_id"]
        if pid not in self.fila_cards:
            return

        card_info = self.fila_cards[pid]
        frame = card_info["frame"]

        if event["status"] == "atendendo":
            card_info["status"] = "atendendo"
            frame.configure(style="Processando.TFrame")

        elif event["status"] == "finalizado":
            sucesso = event.get("sucesso", False)
            card_info["status"] = "finalizado"

            if sucesso:
                frame.configure(style="OK.TFrame")
            else:
                frame.configure(style="Falhou.TFrame")

            # aplicar efeito na reputação
            rep_delta = event.get("reputacao_delta", 0)
            self.reputacao_dia = max(0, min(100, self.reputacao_dia + rep_delta))

            # remover card depois de 1s
            def remover():
                if pid in self.fila_cards:
                    frame.destroy()
                    del self.fila_cards[pid]
            self.master.after(1000, remover)

    # -------------------------------------------------
    # RESUMO HUMANO
    # -------------------------------------------------
    def _atualizar_resumo_humano(self):
        fila_size = self.confeitaria.fila_pedidos.qsize()
        ativos = self.confeitaria.num_atendentes

        # conta quantos estão ocupados
        ocupados = 0
        for a_id, status in self.atendente_status.items():
            if a_id <= ativos and status == "ocupado":
                ocupados += 1

        linhas = []
        linhas.append(f"Há {fila_size} clientes esperando na fila.")
        linhas.append(f"{ocupados} de {ativos} atendentes estão trabalhando agora.")

        if fila_size > ativos * 2:
            linhas.append("🚨 A fila está MUITO grande! Clientes estão indo embora e isso destrói sua reputação.")
        elif ocupados < ativos and ativos > 0:
            linhas.append("⚠ Temos atendente parado e vamos pagar salário mesmo assim. Cuidado com custo fixo!")
        else:
            linhas.append("✅ Equilíbrio bom: ninguém esperando demais e ninguém parado demais.")

        humor = "😀"
        if self.reputacao_dia < 30:
            humor = "😡"
        elif self.reputacao_dia < 60:
            humor = "😐"
        linhas.append(f"Reputação do dia: {self.reputacao_dia}/100 {humor}")

        self.lbl_resumo_texto.config(text="\n".join(linhas))

    # -------------------------------------------------
    # MEDIDOR DE SOBRECARGA
    # -------------------------------------------------
    def update_overload_meter(self, fila_size, num_atendentes):
        capacidade_processamento = num_atendentes * 2

        if fila_size == 0:
            status = "CAPACIDADE LIVRE (OK)"
            cor = "green"
            bg_cor = "#D4EDDA"
        elif fila_size < num_atendentes:
            status = "BAIXA PRESSÃO"
            cor = "darkgreen"
            bg_cor = "#FFF3CD"
        elif fila_size < capacidade_processamento:
            status = "ALTA CONCORRÊNCIA (Atenção!)"
            cor = "orange"
            bg_cor = "#FFF3CD"
        else:
            status = "SOBRECARGA CRÍTICA! (Perdendo Clientes)"
            cor = "red"
            bg_cor = "#F8D7DA"

        self.lbl_sobrecarga.config(text=status, foreground=cor, background=bg_cor)

    # -------------------------------------------------
    # STATUS PRINCIPAL (labels à esquerda)
    # -------------------------------------------------
    def update_status(self):
        c = self.confeitaria

        custo_diario_total = c.num_atendentes * CUSTO_ATENDENTE
        fila_size = c.fila_pedidos.qsize()

        self.lbl_dinheiro.config(text=f"Dinheiro: R${c.dinheiro:.2f}")
        self.lbl_dia.config(text=f"Dia: {c.dia}")
        self.lbl_nivel.config(text=f"Nível: {c.nivel}")
        self.lbl_atendentes.config(
            text=f"Atendentes Ativos: {c.num_atendentes}\n"
                 f"(Custo Diário Total: R${custo_diario_total:.0f})"
        )
        self.lbl_fila.config(text=f"Pedidos na Fila (Concorrência): {fila_size}")
        self.lbl_clientes_dia.config(
            text=(
                f"Atendidos: {c.clientes_atendidos_dia} | "
                f"Perdidos (demora demais): {c.clientes_perdidos_dia}"
            )
        )
        self.lbl_reputacao.config(
            text=f"Reputação: {self.reputacao_dia}/100"
        )

        self.update_overload_meter(fila_size, c.num_atendentes)
        self._sync_atendentes_visiveis()
        self._atualizar_resumo_humano()

    # -------------------------------------------------
    # EVENTOS VINDO DO BACKEND
    # -------------------------------------------------
    def _process_confeitaria_events(self):
        """
        Lê a fila de eventos produzidos pelas threads da Confeitaria e aplica na UI.
        Também mede ociosidade total (pra custo no final do dia).
        """
        while not self.confeitaria.event_queue.empty():
            event = self.confeitaria.event_queue.get_nowait()
            etype = event.get("type", "")

            if etype == "log":
                self.log(event["message"])

            elif etype == "update_ui":
                self.update_status()

            elif etype == "atendente_status":
                self._update_atendente_card_from_event(event)

            elif etype == "pedido_status":
                self._atualizar_card_pedido_from_event(event)

        # atualiza barras de progresso e tempos de espera
        self._tick_atendente_progressbars()
        self._update_cards_espera()

        # medir ociosidade agora:
        # quantos atendentes ativos estão "ociosos" neste tick?
        ativos = self.confeitaria.num_atendentes
        ociosos_agora = 0
        for a_id, status in self.atendente_status.items():
            if a_id <= ativos and status == "ocioso":
                ociosos_agora += 1
        # acumula custo de ociosidade no backend
        # (isso é uma amostragem ~20x por segundo, mas o fator de custo é baixo)
        self.confeitaria.ociosidade_acumulada += ociosos_agora

        # atualiza resumo humano
        self._atualizar_resumo_humano()

        # agenda próximo tick
        self.master.after(50, self._process_confeitaria_events)

    # -------------------------------------------------
    # LOOP DO JOGO (DIAS)
    # -------------------------------------------------
    def start_game(self):
        self.confeitaria.game_running = True
        self.next_day()

    def next_day(self):
        c = self.confeitaria

        # checa falência antes de começar novo dia
        if c.dinheiro <= 0 and c.dia > 0:
            self.end_game(
                "💔 FALIU! Dinheiro zerado. O custo foi alto demais!"
            )
            return

        # cobra salário fixo do dia anterior
        if c.dia > 0:
            custo_salarios = c.num_atendentes * CUSTO_ATENDENTE

            # cobra também custo de ociosidade do dia anterior
            custo_ociosidade = c.ociosidade_acumulada * CUSTO_OCIOSIDADE_FATOR

            total_custo_fixos = custo_salarios + custo_ociosidade
            self.log(f"💰 Salários fixos: -R${custo_salarios:.0f}")
            self.log(f"💤 Custo de Ociosidade: -R${custo_ociosidade:.0f}")
            c.dinheiro -= total_custo_fixos

        # limpa o log visual para o novo dia
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete(1.0, tk.END)
        self.log_text.configure(state=tk.DISABLED)

        # reseta contadores do novo dia
        c.dia += 1
        c.clientes_atendidos_dia = 0
        c.clientes_perdidos_dia = 0
        c.clientes_abandonados_fim_dia = 0
        c.ociosidade_acumulada = 0.0

        # reputação cai um pouco de um dia pro outro (natural: sempre tem um boato ruim rolando)
        self.reputacao_dia = max(10, self.reputacao_dia - 5)

        self.dia_atual_start_time = time.time()

        self.log(f"--- INÍCIO DO DIA {c.dia} (NÍVEL {c.nivel}) ---")

        # limpa cards visuais de fila antiga
        for pid, info in list(self.fila_cards.items()):
            info["frame"].destroy()
        self.fila_cards.clear()

        # começa chegada de clientes
        self.master.after(100, self._cliente_arrival_loop)

        # inicia cronômetro do dia
        self.game_loop_id = self.master.after(1000, self._update_game)

        self.update_status()

    def _cliente_arrival_loop(self):
        c = self.confeitaria
        tempo_passado = time.time() - self.dia_atual_start_time

        if tempo_passado < DURACAO_DIA_SEGUNDOS and self.confeitaria.game_running:

            # Fator reputação: se reputação tá baixa, vem menos cliente.
            fator_reputacao = max(0.1, self.reputacao_dia / 100.0)

            # taxa base cresce com o nível
            taxa_chegada_base = 0.05 + (c.nivel - 1) * 0.05
            taxa_chegada = taxa_chegada_base * fator_reputacao

            fila_atual = c.fila_pedidos.qsize()

            # Proteção: se a fila já é absurda, cliente nem entra e tua reputação sofre
            if fila_atual >= LIMITE_FILA_CLIENTES:
                if random.random() < taxa_chegada:
                    self.log("🚫 Cliente viu a fila gigante e nem entrou na confeitaria.")
                    # reputação cai levemente quando as pessoas fogem só de olhar
                    self.reputacao_dia = max(0, self.reputacao_dia - 1)
                self.master.after(200, self._cliente_arrival_loop)
                return

            # Cliente novo chega?
            if random.random() < taxa_chegada:
                dificuldade = 1.0 + (c.nivel - 1) * 0.2
                pedido_id = random.randint(1000, 9999)
                pedido = {
                    'id': pedido_id,
                    'dificuldade': dificuldade,
                    'hora_chegada': time.time(),
                }

                c.fila_pedidos.put(pedido)

                self.log(f"⭐ Cliente {pedido_id} chegou! Dificuldade x{dificuldade:.1f}")
                self._criar_card_cliente(pedido)

                self.update_status()

            self.master.after(200, self._cliente_arrival_loop)
        else:
            # acabou a CHEGADA de clientes
            self.log(f"--- FIM DA CHEGADA DE CLIENTES ({int(tempo_passado)}s) ---")

    def _update_game(self):
        """
        Atualiza o contador de tempo do dia.
        Quando o dia termina, chama _close_shop() pra tratar fila restante.
        """
        c = self.confeitaria
        tempo_passado = time.time() - self.dia_atual_start_time
        tempo_restante = DURACAO_DIA_SEGUNDOS - tempo_passado

        # atualiza label do relógio
        self.lbl_tempo.config(
            text=f"Tempo Restante: {max(0, int(tempo_restante))} segundos"
        )

        self.update_status()

        if tempo_passado < DURACAO_DIA_SEGUNDOS:
            # ainda tem expediente rolando
            self.game_loop_id = self.master.after(1000, self._update_game)
        else:
            # terminou o expediente! Fecha a loja e calcula quem sobrou sem atendimento.
            self._close_shop()

    def _close_shop(self):
        """
        A loja fechou. Agora:
        - Tudo que AINDA está na fila (ninguém começou a atender) é abandono no fechamento.
        - Isso derruba reputação forte.
        - NÃO gera multa.
        - Tira esses clientes da interface.
        Depois disso, chama o resumo do dia.
        """
        c = self.confeitaria

        # esvaziar a fila QUE SOBROU
        restantes = 0
        while True:
            try:
                pedido_restante = c.fila_pedidos.get_nowait()
                restantes += 1
                # remover card visual desse cara também
                pid = pedido_restante['id']
                if pid in self.fila_cards:
                    self.fila_cards[pid]["frame"].destroy()
                    del self.fila_cards[pid]

            except queue.Empty:
                break

        c.clientes_abandonados_fim_dia = restantes

        if restantes > 0:
            self.log(f"🏁 Loja fechou com {restantes} clientes ainda esperando sem atendimento.")
            # reputação despenca proporcional
            queda_rep = restantes * PESO_ABANDONO_FECHAMENTO
            self.reputacao_dia = max(0, self.reputacao_dia - queda_rep)

        # Depois de fechar, ninguém mais sendo atendido? Podemos ir direto pro resumo
        self.master.after(500, self._end_day_summary)

    def _end_day_summary(self):
        """
        Mostra janela de resumo do dia e decide promoção/falência.
        """
        c = self.confeitaria

        total_clientes = c.clientes_atendidos_dia + c.clientes_perdidos_dia + c.clientes_abandonados_fim_dia

        promovido = False
        falencia = False

        # Regra de promoção:
        # - Se menos de 20% dos clientes tiveram problema (perdidos por demora OU abandonados no fechamento)
        # - E você ainda tem grana > 100
        if total_clientes > 0:
            clientes_problema = c.clientes_perdidos_dia + c.clientes_abandonados_fim_dia
            taxa_ruim = clientes_problema / total_clientes

            if taxa_ruim < 0.2 and c.dinheiro > 100:
                c.nivel += 1
                promovido = True
                self.log("⭐ PROMOÇÃO! Gestão boa de paralelismo. Amanhã vem ainda mais gente!")
            elif c.dinheiro <= 0:
                falencia = True
        else:
            # ninguém passou hoje, se tá sem dinheiro você cai
            if c.dinheiro <= 0:
                falencia = True

        if c.dinheiro <= 0:
            falencia = True

        # CALCULAR custo de ociosidade do dia (já cobramos no início do PRÓXIMO dia,
        # mas vamos mostrar agora no resumo pra fins didáticos)
        custo_ociosidade_preview = c.ociosidade_acumulada * CUSTO_OCIOSIDADE_FATOR

        resumo = tk.Toplevel(self.master)
        resumo.title(f"Resumo do Dia {c.dia}")
        resumo.geometry("420x420")
        resumo.transient(self.master)
        resumo.grab_set()

        frame = ttk.Frame(resumo, padding=15)
        frame.pack(fill='both', expand=True)

        titulo = ttk.Label(
            frame,
            text=f"FIM DO DIA {c.dia}",
            font=('Arial', 14, 'bold')
        )
        titulo.pack(pady=5)

        # Monta texto de resumo
        texto_resumo = (
            f"Clientes Atendidos 😀: {c.clientes_atendidos_dia}\n"
            f"Perdidos (esperaram demais e foram embora) 😭: {c.clientes_perdidos_dia}\n"
            f"Sem atendimento no fechamento da loja (hora extra negada) ⏰: {c.clientes_abandonados_fim_dia}\n\n"
            f"Reputação final do dia: {self.reputacao_dia}/100\n"
            f"Custo 'gente parada' acumulado hoje (vai ser cobrado amanhã): R${custo_ociosidade_preview:.0f}\n"
            f"Dinheiro atual: R${c.dinheiro:.2f}\n"
        )

        ttk.Label(
            frame,
            text=texto_resumo,
            justify="left",
            font=('Arial', 11)
        ).pack(anchor='w', pady=5)

        if promovido:
            ttk.Label(
                frame,
                text="RESULTADO: ⭐ PROMOVIDO DE NÍVEL! Sua fama está crescendo.",
                foreground="green",
                font=('Arial', 11, 'bold')
            ).pack(anchor='w', pady=5)
        elif falencia:
            ttk.Label(
                frame,
                text="RESULTADO: 💔 FALÊNCIA. Dinheiro insuficiente para continuar.",
                foreground="red",
                font=('Arial', 11, 'bold')
            ).pack(anchor='w', pady=5)
        else:
            ttk.Label(
                frame,
                text="RESULTADO: Você sobreviveu ao dia. Bora continuar.",
                foreground="blue",
                font=('Arial', 11, 'bold')
            ).pack(anchor='w', pady=5)

        def proximo():
            resumo.destroy()
            if falencia:
                self.end_game(
                    "💔 FALIU! Dinheiro insuficiente para continuar."
                )
            else:
                self.next_day()

        ttk.Button(
            frame,
            text="▶ Próximo Dia",
            command=proximo
        ).pack(pady=15, fill='x')

    def end_game(self, message):
        self.confeitaria.game_running = False
        messagebox.showinfo(
            "Fim de Jogo",
            f"{message}\nDinheiro Final: R${self.confeitaria.dinheiro:.2f}"
        )
        self.master.destroy()


# ==============================
# 4. EXECUÇÃO PRINCIPAL
# ==============================

if __name__ == "__main__":
    root = tk.Tk()
    app = GameApp(master=root)

    def fechar():
        app.end_game("Jogo encerrado.")
    root.protocol("WM_DELETE_WINDOW", fechar)

    root.mainloop()
