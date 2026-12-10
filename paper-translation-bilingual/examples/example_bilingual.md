# 双语对照稿（视图 A：块式对照）

源文件：sample_2p.pdf　段数：50　术语：13 条（locked=True）


**─── S0001 · p.1 · 文前 · title（标题） ───**

EN  Tree of Thoughts: Deliberate Problem Solving with Large Language Models

ZH  思维树（Tree of Thoughts, ToT）：用大语言模型进行审慎的问题求解

译法依据  标题；术语按台账，deliberate 译“审慎的”


**─── S0002 · p.1 · 文前 · affiliation（单位） ───**

EN  Shunyu Yao Princeton University

ZH  Shunyu Yao（普林斯顿大学）

译法依据  作者与单位保留原名（不翻译清单）


**─── S0003 · p.1 · 文前 · affiliation（单位） ───**

EN  Dian Yu Google DeepMind

ZH  Dian Yu（Google DeepMind）

译法依据  同上


**─── S0004 · p.1 · 文前 · affiliation（单位） ───**

EN  Jeffrey Zhao Google DeepMind

ZH  Jeffrey Zhao（Google DeepMind）

译法依据  同上


**─── S0005 · p.1 · 文前 · affiliation（单位） ───**

EN  Izhak Shafran Google DeepMind

ZH  Izhak Shafran（Google DeepMind）

译法依据  同上


**─── S0006 · p.1 · 文前 · affiliation（单位） ───**

EN  Thomas L. Griffiths Princeton University

ZH  Thomas L. Griffiths（普林斯顿大学）

译法依据  同上


**─── S0007 · p.1 · 文前 · affiliation（单位） ───**

EN  Yuan Cao Google DeepMind

ZH  Yuan Cao（Google DeepMind）

译法依据  同上


**─── S0008 · p.1 · 文前 · affiliation（单位） ───**

EN  Karthik Narasimhan Princeton University

ZH  Karthik Narasimhan（普林斯顿大学）

译法依据  同上


**─── S0009 · p.1 · Abstract · heading（章节标题） ───**

EN  # Abstract
ZH  # 摘要

译法依据  章节标题译名词短语，不加句号


**─── S0010 · p.1 · Abstract · body（正文） ───**

EN  Language models are increasingly being deployed for general problem solving across a wide range of tasks, but are still confined to token-level, left-to-right decision-making processes during inference. This means they can fall short in tasks that require exploration, strategic lookahead, or where initial decisions play a pivotal role. To surmount these challenges, we introduce a new framework for language model inference, “Tree of Thoughts” (ToT), which generalizes over the popular “Chain of Thought” approach to prompting language models, and enables exploration over coherent units of text (“thoughts”) that serve as intermediate steps toward problem solving. ToT allows LMs to perform deliberate decision making by considering multiple different reasoning paths and self-evaluating choices to decide the next course of action, as well as looking ahead or backtracking when necessary to make global choices. Our experiments show that ToT significantly enhances language models’ problem-solving abilities on three novel tasks requiring non-trivial planning or search: Game of 24, Creative Writing, and Mini Crosswords. For instance, in Game of 24, while GPT-4 with chain-of-thought prompting only solved 4% of tasks, our method achieved a success rate of 74%. Code repo with all prompts: https://github.com/princeton-nlp/tree-of-thought-llm.

ZH  语言模型正被越来越多地部署用于广泛任务上的通用问题求解，但其推理时的决策过程仍局限于词元级、从左到右的方式。这意味着它们在需要探索、战略性前瞻或初始决策起关键作用的任务中可能力有不逮。为克服这些挑战，我们提出一种新的语言模型推理框架“思维树”（Tree of Thoughts, ToT），它推广了流行的“思维链”方法，使模型能够探索连贯的文本单元（“思维”），并将其作为通向问题求解的中间步骤。思维树让语言模型得以进行审慎的决策：考虑多条不同的推理路径，通过自我评估各种选择来决定下一步行动，并在必要时前瞻或回溯以做出全局选择。实验表明，思维树在三个需要非平凡规划或搜索的新任务——24 点游戏（Game of 24）、创意写作（Creative Writing）和迷你填字游戏（Mini Crosswords）——上显著增强了语言模型的问题求解能力。例如，在 24 点游戏中，采用思维链提示的 GPT-4 仅解出 4% 的任务，而我们的方法达到 74% 的成功率。包含全部提示的代码仓库：https://github.com/princeton-nlp/tree-of-thought-llm。

译法依据  术语全部按台账；“fall short”译“力有不逮”保留弱化语气；only→仅；占位符原位保留
不确定  思维树／思维链为领域通行译法，本次自测未做外部核验


**─── S0012 · p.1 · 1 Introduction · heading（章节标题） ───**

EN  # 1 Introduction
ZH  # 1 引言

译法依据  编号 1 按占位符回填；名词短语不加句号


**─── S0013 · p.1 · 1 Introduction · body（正文） ───**

EN  Originally designed to generate text, scaled-up versions of language models (LMs) such as GPT [25, 26, 1, 23] and PaLM [5] have been shown to be increasingly capable of performing an ever wider range of tasks requiring mathematical, symbolic, commonsense, and knowledge reasoning. It is perhaps surprising that underlying all this progress is still the original autoregressive mechanism for generating text, which makes token-level decisions one by one and in a left-to-right fashion. Is such a simple mechanism sufficient for a LM to be built toward a general problem solver? If not, what problems would challenge the current paradigm, and what should be alternative mechanisms?

ZH  语言模型（LM）最初为生成文本而设计，其规模化版本——如 GPT [25, 26, 1, 23] 和 PaLM [5]——已被证明能够完成越来越广泛的需要数学、符号、常识与知识推理的任务。或许令人惊讶的是，支撑这一切进展的仍是最初的自回归文本生成机制，它逐次一个、以从左到右的方式做出词元级决策。如此简单的机制足以让语言模型成为通用问题求解器吗？如果不能，哪些问题会挑战当前范式，替代机制又应当是什么？

译法依据  引用标记按占位符原位保留；dual process 铺垫句保留疑问语气


**─── S0014 · p.1 · 1 Introduction · body（正文） ───**

EN  The literature on human cognition provides some clues to answer these questions. Research on “dual process” models suggests that people have two modes in which they engage with decisions – a fast, automatic, unconscious mode (“System 1”) and a slow, deliberate, conscious mode (“System 2”) [30, 31, 16, 15]. These two modes have previously been connected to a variety of mathematical models used in machine learning. For example, research on reinforcement learning in humans and other animals has explored the circumstances under which they engage in associative “model free” learning or more deliberative “model based” planning [7]. The simple associative token-level choices of LMs are also reminiscent of “System 1”, and thus might benefit from augmentation by a more deliberate “System 2” planning process that (1) maintains and explores diverse alternatives for current

ZH  关于人类认知的文献为回答这些问题提供了线索。“双过程”模型的研究提示，人有两种决策模式——快速、自动、无意识的模式（“系统 1”）和缓慢、审慎、有意识的模式（“系统 2”）[30, 31, 16, 15]。这两种模式此前已与机器学习中使用的多种数学模型相联系。例如，针对人类和其他动物的强化学习研究探讨了它们在何种情形下采取联想式的“无模型”学习，或更为审慎的“基于模型”的规划 [7]。语言模型简单的联想式词元级选择也让人联想到“系统 1”，因此可能受益于由更审慎的“系统 2”规划过程来增强，该过程（1）维持并探索针对当前

译法依据  System 1/2 按台账译“系统 1/2”并用占位符回填编号；无模型／基于模型对举；suggests（3级）按强度阶梯译“提示”
不确定  本段在页 1 末尾截断（…for current），续文位于 S0045，见该段


**─── S0015 · p.1 · 1 Introduction · body（正文） ───**

EN  37th Conference on Neural Information Processing Systems (NeurIPS 2023).

ZH  第 37 届神经信息处理系统大会 (NeurIPS 2023) 论文。

译法依据  页脚会议信息，照译
不确定  页脚非正文，保留并标注


**─── S0016 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  乱码段，不猜测内容
不确定  p2 图 1 内嵌文字乱码（unreadable_glyph_text）；如需译出应渲染该页走 OCR


**─── S0017 · p.2 · 1 Introduction · body（正文） ───**

EN  aÊĠĵŗƓŤƆˤſĵŤò

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0018 · p.2 · 1 Introduction · body（正文） ───**

EN  jũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0019 · p.2 · 1 Introduction · body（正文） ───**

EN  jũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0020 · p.2 · 1 Introduction · body（正文） ───**

EN  ˤjũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0021 · p.2 · 1 Introduction · body（正文） ───**

EN  ˤjũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0022 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱÊʲˤGj

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0023 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱæʲˤ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0024 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱíʲˤÉĵÉˤʱĵũŗŝʲ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0025 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱçʲˤ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0026 · p.2 · 1 Introduction · body（正文） ───**

EN  GĮŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0027 · p.2 · 1 Introduction · body（正文） ───**

EN  GĮŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0028 · p.2 · 1 Introduction · body（正文） ───**

EN  GĮŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0029 · p.2 · 1 Introduction · body（正文） ───**

EN  GĮŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0030 · p.2 · 1 Introduction · body（正文） ───**

EN  ˤˤƛĎĵũĈĎƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0031 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0032 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0033 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0034 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0035 · p.2 · 1 Introduction · body（正文） ───**

EN  ʟʟ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0036 · p.2 · 1 Introduction · body（正文） ───**

EN  aÊĠĵŗƓŤƆˤſĵŤò

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0037 · p.2 · 1 Introduction · body（正文） ───**

EN  jũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0038 · p.2 · 1 Introduction · body（正文） ───**

EN  jũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0039 · p.2 · 1 Introduction · body（正文） ───**

EN  ˤjũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0040 · p.2 · 1 Introduction · body（正文） ───**

EN  ˤjũƜŔũƜ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0041 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱÊʲˤGĮŔũƜˁjũƜŔũƜˤ ʱçʲˤ ŗĵĭŔƜđĮĈˤʱGjʲ ŗĵĭŔƜđĮĈˤʱ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0042 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱçʲˤòĦƙˤ ƀƓƜĎˤ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0043 · p.2 · 1 Introduction · body（正文） ───**

EN  ʱíʲˤÉŗòòˤĵƙˤĎĵũĈĎŤŝˤʱÉĵÉʲ

ZH  【源文乱码：图 1 内嵌矢量文字，非标准字体编码，无法判读，不予翻译】

译法依据  同上
不确定  同 S0016


**─── S0044 · p.2 · 1 Introduction · figure_caption（图题注） ───**

EN  Figure 1: Schematic illustrating various approaches to problem solving with LLMs. Each rectangle box represents a thought, which is a coherent language sequence that serves as an intermediate step toward problem solving. See concrete examples of how thoughts are generated, evaluated, and searched in Figures 2,4,6.

ZH  Figure 1：用大语言模型进行问题求解的多种方法示意图。每个矩形框代表一个“思维”，即一段连贯的语言序列，充当通向问题求解的中间步骤。关于思维如何生成、评估与搜索的具体示例见 Figures 2,4,6。

译法依据  题注体：编号占位符前置，名词短语，不加句号式陈述
不确定  —


**─── S0045 · p.2 · 1 Introduction · body（正文） ───**

EN  choices instead of just picking one, and (2) evaluates its current status and actively looks ahead or backtracks to make more global decisions.

ZH  ……选择，而不是只择其一；（2）评估自身当前状态，并主动前瞻或回溯，以做出更全局的决策。

译法依据  跨页续文（S0014 的末段），instead of 译“而不是”
不确定  本段为跨页断裂段的续文，句首不完整，建议人工对照原 PDF 第 2 页


**─── S0046 · p.2 · 1 Introduction · body（正文） ───**

EN  To design such a planning process, we return to the origins of artificial intelligence (and cognitive science), drawing inspiration from the planning processes explored by Newell, Shaw, and Simon starting in the 1950s [21, 22]. Newell and colleagues characterized problem solving [21] as search through a combinatorial problem space, represented as a tree. We thus propose the Tree of Thoughts (ToT) framework for general problem solving with language models. As Figure 1 illustrates, while existing methods (detailed below) sample continuous language sequences for problem solving, ToT actively maintains a tree of thoughts, where each thought is a coherent language sequence that serves as an intermediate step toward problem solving (Table 1). Such a high-level semantic unit allows the LM to self-evaluate the progress different intermediate thoughts make towards solving the problem through a deliberate reasoning process that is also instantiated in language (Figures 2,4,6). This implementation of search heuristics via LM self-evaluation and deliberation is novel, as previous search heuristics are either programmed or learned. Finally, we combine this language-based capability to generate and evaluate diverse thoughts with search algorithms, such as breadth-first search (BFS) or depth-first search (DFS), which allow systematic exploration of the tree of thoughts with lookahead and backtracking.

ZH  为设计这样的规划过程，我们回到人工智能（与认知科学）的源头，从 Newell、Shaw 和 Simon 自 1950s 起探索的规划过程中汲取灵感 [21, 22]。Newell 及同事将问题求解 [21] 刻画为在组合问题空间中的搜索，该空间可表示为一棵树。据此，我们提出面向语言模型通用问题求解的思维树（Tree of Thoughts, ToT）框架。如 Figure 1 所示，现有方法（详见下文）为问题求解采样连续的语言序列，而思维树主动维护一棵思维之树，其中每个思维都是一段连贯的语言序列，充当通向问题求解的中间步骤（Table 1）。这种高层语义单元使语言模型能够通过同样以语言实例化的审慎推理过程，自我评估不同中间思维对解决问题的推进程度（Figures 2,4,6）。

译法依据  引用与图表编号全部占位符回填；思维树按台账
不确定  —


**─── S0047 · p.2 · 1 Introduction · body（正文） ───**

EN  Empirically, we propose three new problems that challenge existing LM inference methods even with the state-of-the-art language model, GPT-4 [23]: Game of 24, Creative Writing, and Crosswords (Table 1). These tasks require deductive, mathematical, commonsense, lexical reasoning abilities, and a way to incorporate systematic planning or search. We show ToT obtains superior results on all three tasks by being general and flexible enough to support different levels of thoughts, different ways to generate and evaluate thoughts, and different search algorithms that adapt to the nature of different problems. We also analyze how such choices affect model performances via systematic ablations and discuss future directions to better train and use LMs.

ZH  在实证上，我们提出三个新问题，即便使用最先进的语言模型 GPT-4 [23]，现有语言模型推理方法也难以应对：24 点游戏（Game of 24）、创意写作（Creative Writing）和填字游戏（Crosswords）（Table 1）。这些任务需要演绎、数学、常识与词汇推理能力，以及纳入系统性规划或搜索的途径。我们证明，思维树在全部三个任务上取得更优结果，因为它足够通用与灵活，能支持不同层级的思维、不同的思维生成与评估方式，以及适应不同问题性质的不同搜索算法。

译法依据  show 在此语境为结果陈述，译“我们证明”与原文 5 级强度一致
不确定  —


**─── S0049 · p.2 · 2 Background · heading（章节标题） ───**

EN  # 2 Background
ZH  # 2 背景

译法依据  编号 2 占位符回填；名词短语


**─── S0050 · p.2 · 2 Background · body（正文） ───**

EN  We first formalize some existing methods that use large language models for problem-solving, which our approach is inspired by and later compared with. We use p θ to denote a pre-trained LM with parameters θ, and lowercase letters x, y, z, s, · · · to Q denote a language sequence, i.e. x = n (x[1], · · · , x[n]) where each x[i] is a token, so that p θ (x) = i=1 p θ (x[i]|x[1...i]). We use uppercase letters S, · · · to denote a collection of language sequences.

ZH  我们首先形式化几种使用大语言模型进行问题求解的现有方法，我们的方法受其启发并将与之比较。我们用 pθ 表示参数为 θ 的预训练语言模型，用小写字母 x, y, z, s, · · · 表示语言序列，即 x = (x[1], · · · , x[n])，其中每个 x[i] 是一个词元，从而 pθ(x) = Π_{i=1}^{n} pθ(x[i]|x[1...i])。我们用大写字母 S, · · · 表示语言序列的集合。

译法依据  公式变量不译；占位符回填
不确定  源文公式下标在文字层错位（“toQ denote”“x = n (...)”），已按数学语义还原，建议对照原 PDF 第 2 页公式


**─── S0051 · p.2 · 2 Background · body（正文） ───**

EN  Input-output (IO) prompting is the most common way to turn a problem input x into output y with LM: y ∼ p θ (y|prompt IO (x)), where prompt IO (x) wraps input x with task instructions and/or few-shot input-output examples. For simplicity, let us denote p prompt (output | input) = θ p θ (output | prompt(input)), so that IO prompting can be formulated as y ∼ p IO θ (y|x).

ZH  输入-输出（IO）提示是用语言模型把问题输入 x 转化为输出 y 的最常见方式：y ∼ pθ(y|promptIO(x))，其中 promptIO(x) 用任务指令和/或少样本输入-输出示例包装输入 x。为简洁起见，记 pprompt_θ(output | input) = pθ(output | prompt(input))，于是 IO 提示可表示为 y ∼ pIO_θ(y|x)。

译法依据  IO 按台账译“输入-输出”；公式原样
不确定  —


**─── S0052 · p.2 · 2 Background · page_number（page_number） ───**

EN  2

ZH  【未译】



## 附录：术语台账

| 术语 | 缩写 | 锁定译名 | 依据 | 置信度 | 首现 |
|---|---|---|---|---|---|
| Tree of Thoughts | ToT | 思维树 | 原文语境（S0010 首现定义） | 0.92 | ?/S0001 |
| System 1 | — | 系统 1 | 认知心理学通行（双过程理论） | 0.9 | 1 Introduction/S0014 |
| System 2 | — | 系统 2 | 认知心理学通行（双过程理论） | 0.9 | 1 Introduction/S0014 |
| Chain of Thought | — | 思维链 | 领域通行译法 | 0.9 | Abstract/S0010 |
| dual process | — | 双过程 | 认知心理学通行 | 0.88 | 1 Introduction/S0014 |
| model free | — | 无模型 | 强化学习通行 | 0.85 | 1 Introduction/S0014 |
| model based | — | 基于模型 | 强化学习通行 | 0.85 | 1 Introduction/S0014 |
| token-level | — | 词元级 | 领域通行（token 译词元） | 0.88 | Abstract/S0010 |
| Input-output | IO | 输入-输出 | 原文语境（S0051 定义 IO prompting） | 0.9 | 2 Background/S0051 |
| Creative Writing | — | 创意写作 | 原文语境（任务名） | 0.85 | Abstract/S0010 |
| thoughts | — | 思维 | 原文语境（ToT 定义的文本单元） | 0.85 | Abstract/S0010 |
| left-to-right | — | 从左到右 | 原文语境 | 0.6 | Abstract/S0010 |
| problem-solving | — | 问题求解 | 计算机科学通行 | 0.85 | Abstract/S0010 |
