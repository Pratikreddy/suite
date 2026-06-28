# X Annotation Random 25 Audit Input
Rows audited from 205 annotated X rows. Media-backed rows: 163. Seed: 20260628.
Contact sheet: `agent-ops/proof/2026-06-28-annotation-x-205-random25-contact.png`

## A01 - @HowToPrompt__ post
- id: `item:708d141b73d5547b9a10f6cc7806ff68`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2064335541970391069-7240789d358a93cd9e991934.jpg`
- type/conf: `tool` / `1.0`
- gist: Pydantic has open-sourced Monty, a new Rust-based Python interpreter for AI agents that runs code directly in the process, avoiding Docker containers and offering faster startup times.
- tags: ['AI', 'LLM', 'Python', 'Rust', 'Docker', 'Sandboxing', 'Interpreter', 'Agent', 'Open Source', 'Performance', 'Security']
- entities: [{'kind': 'product', 'value': 'Monty'}, {'kind': 'organization', 'value': 'Pydantic'}, {'kind': 'programming_language', 'value': 'Python'}, {'kind': 'programming_language', 'value': 'Rust'}, {'kind': 'software', 'value': 'Docker'}, {'kind': 'github_repo', 'value': 'pydantic/monty'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "Pydantic's Monty tool offers a Docker-free, faster, and cheaper way to run LLM-generated Python code for AI agents.", "content_type": "tool", "domains": [], "evidence_summary": "The post and accompanying image describe Monty, a new Python interpreter from Pydantic, highlighting its advantages over Docker for running LLM-generated code in AI agents, including faster startup, reduced cost, and enhanced security through Rust isolation. Comments discuss its implications and compare it to other solutions.", "extracted_text": ["Docker for AI Agents is officially over Pydantic open-sourced a new way to run LLM-generated code that: - does not need Docker. - does not spin up containers. - does not call any cloud sandbox. - does not cost a cent to run. It's called Monty. Instead of spinning up a Docker container every time your agent writes code, it runs Python directly in your own process, locked down by a tiny Rust interpreter that controls every filesystem, network, and env call. boots in 0.06ms. ~3,000x faster than a Docker container. snapshots execution to bytes so you can pause and resume mid-run. no containers. no images. no daemon. 100% open source.", "A minimal, secure Python interpreter written in Rust for use by AI.", "Monty avoids the cost, latency, complexity and general faff of using a full container based sandbox for running LLM generated code.", "Instead, it lets you safely run Python code written by an LLM embedded in your agent, with startup times measured in single digit microseconds not hundreds of milliseconds.", "What Monty can do:\n• Run a reasonable subset of Python code - enough for your agent to express what it wants to do\n• Completely block access to the host environment: filesystem, env variables and network access are all implemented via external function calls the developer can control\n• Call functions on the host - only functions you give it access to\n• Run typechecking - monty supports full modern python type hints and comes with ty included in a single binary to run typechecking\n• Be snapshotted to bytes at external function calls, meaning you can store the interpreter state in a file or database, and resume later\n• Startup extremely fast (<1µs to go from code to execution result), and has runtime performance that is similar to CPython (generally between 5x faster and 5x slower)\n• Be called from Rust, Python, or Javasc`
- packet text preview: Docker for AI Agents is officially over Pydantic open-sourced a new way to run LLM-generated code that: - does not need Docker. - does not spin up containers. - does not call any cloud sandbox. - does not cost a cent to run. It's called Monty. Instead of spinning up a

@HowToAI_: How To Prompt Subscribe Docker for AI Agents is officially over Pydantic open-sourced a new way to run LLM-generated code that: - does not need Docker. - does not spin up containers. - does not call any cloud sandbox. - does not cost a cent to run. It's called Monty. Instead of spinning up a Docker container every time your agent writes code, it runs Python directly in your own process, locked down by a tiny Rust interpreter that controls every filesystem, network, and env call. boots in 0.06ms. ~3,000x faster than a Docker container. snapshots execution to bytes so you can pause and resume mid-run. no containers. no images. no daemon. 100% open source. 6:45 PM · Jun 9, 2026 Views Relevant View quotes

@Crypto
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A02 - @thisguyknowsai post
- id: `item:a07d00346f0a5ac698f7aeac6b821e4d`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2070445026233172314-d557c1b14ef1f03029bf3a89.jpg`
- type/conf: `tool` / `1.0`
- gist: The post announces the success of MemPalace, an AI memory tool that runs locally, is free, and prioritizes user privacy, while cautioning against imposter sites.
- tags: ['AI', 'memory tools', 'local-first', 'privacy', 'open-source', 'GitHub', 'PyPI', 'ChromaDB', 'backend', 'verbatim storage', 'semantic search']
- entities: [{'kind': 'product', 'value': 'MemPalace'}, {'kind': 'github_repo', 'value': 'thisguyknowsai/MemPalace'}, {'kind': 'domain', 'value': 'mempalaceofficial.com'}, {'kind': 'product', 'value': 'Claude Code'}, {'kind': 'product', 'value': 'ChromaDB'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "MemPalace is a superior, privacy-focused AI memory tool that outperforms alternatives and runs locally without API calls.", "content_type": "tool", "domains": ["mempalaceofficial.com"], "key_points": ["MemPalace is a local-first AI memory tool.", "It offers verbatim storage and pluggable backends.", "It boasts high performance on LongMemEval with zero API calls.", "The tool prioritizes user privacy, with nothing leaving the machine unless opted in.", "It warns against imposter websites and directs users to official sources like GitHub and PyPI.", "The default retrieval layer is ChromaDB, with an interface defined in mempalace/backends/base.py."], "repos": ["thisguyknowsai/MemPalace"]}`
- packet text preview: Brady Long 23h RIP paid AI memory tools. MemPalace just hit 49K stars for one reason: it outperforms everything, runs locally, costs nothing, and never sends yo... · 10 replies · self_thread, image
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A03 - @Will_Yang_ post
- id: `item:607b2a54cef75ff7af1527d3b85ff89a`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2066706716662923656-722e275a9b6f0cd7e84e2125.jpg`
- type/conf: `personal` / `1.0`
- gist: A user shares a video demonstrating AI-generated imagery of Jerry from Tom and Jerry, prompting discussion about AI capabilities and tools.
- tags: ['AI', 'Generative AI', 'Image Generation', 'Video', 'Tom and Jerry', 'Jerry', 'AI Studio', 'Gemini', 'Bing Images', 'Prompt Engineering', 'Technology', 'Digital Art', 'AI Tools', 'AI Models', 'Comparison', 'Evolution of Technology']
- entities: [{'kind': 'person', 'value': 'Will Yang'}, {'kind': 'person', 'value': 'Jerry'}, {'kind': 'person', 'value': 'Caigu'}, {'kind': 'person', 'value': 'cryptosnow.bnb'}, {'kind': 'person', 'value': 'Witt Wang'}, {'kind': 'person', 'value': 'Plateau Vision'}, {'kind': 'person', 'value': 'Jesus101'}, {'kind': 'person', 'value': 'Isaac Kinuthia'}, {'kind': 'product', 'value': 'Gemini'}, {'kind': 'product', 'value': 'AI Studio'}, {'kind': 'product', 'value': 'Steam'}, {'kind': 'product', 'value': 'PS'}, {'kind': 'domain', 'value': 'x.com'}, {'kind': 'domain', 'value': 'bing.com'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "AI models like Gemini can generate realistic and dynamic imagery, making characters appear to leap out of screens.", "content_type": "personal", "domains": ["x.com", "bing.com"], "evidence_summary": "The post includes a video demonstrating AI-generated imagery of Jerry from Tom and Jerry, with users discussing the AI model used (Gemini) and comparing it to previous methods. The OCR and media descriptions confirm the visual content and search context.", "extracted_text": ["Translated from Chinese Show original Gemini is still too authoritative, making the characters in the computer smoothly leap out of the screen and step into reality.", "Will Yang Translated from Chinese Show original First, take a photo with the computer and Jerry, then use the prompt: 2D Jerry naturally jumps out from the screen, transforming into a cute 3D stereoscopic Jerry, with big eyes and vivid expressions, standing lively on the palm with natural movements. Realistic hand skin", "才谷 | 哪吒商业评论 Translated from Chinese Show original I just remembered that Steam has a wallpaper software— isn't that idea a bit too bold?", "Will Yang 那很大胆了", "cryptosnow.bnb Translated from Chinese Show original Excuse me, what is this made with? When I tried using Google's AI Studio, it told me it doesn't work.", "Witt | AI职场热点老兵 Translated from Chinese Show original This is way too fun... Which model of Gemini?", "Plateau Vision Translated from Chinese Show original 5 years ago, the image I made with PS—although it could also be turned into a video, the operation was very complicated. 5 years later, it only takes one prompt", "Will Yang omini", "Will Yang Translated from Chinese Show original Check the comment section", "Will Yang Translated from Chinese Show original Changes of the Times", "Jesus101@Jesus101_igkAdThe Covenant God Has Gifted Us — and the Covenant Legal Code Book by Isaac Kinuthia24408733.4M", "Jerry", "Microsoft Bing jerry"], "key_points": ["Demonstration of AI-generated imagery of Jerry from Tom and Jerry.", "Discussion on the capabilities of AI models like Gemini.", "Comparison of current AI image generation with past methods (e.g., Photoshop).", "Inquiry about the specific AI models used.", "Mention of Steam wallpaper software as a related concept."], "media_descriptions": ["A video showing a computer screen displaying a Bing image search result for 'Jerry' from Tom and Jerr`
- packet text preview: Translated from Chinese Show original Gemini is still too authoritative, making the characters in the computer smoothly leap out of the screen and step into reality.

@Will_Yang_: Will Yang Translated from Chinese Show original First, take a photo with the computer and Jerry, then use the prompt: 2D Jerry naturally jumps out from the screen, transforming into a cute 3D stereoscopic Jerry, with big eyes and vivid expressions, standing lively on the palm with natural movements. Realistic hand skin

@realCaigu: 才谷 | 哪吒商业评论 Translated from Chinese Show original I just remembered that Steam has a wallpaper software— isn't that idea a bit too bold?

@Will_Yang_: Will Yang 那很大胆了

@cryptosnow11: cryptosnow.bnb Translated from Chinese Show original Excuse me, what is this made with? When I tried using Google's AI Studio, it told me it doesn't work.

@WittWang01: Witt | AI职场热点老兵 Translated from Chinese Show original This is way too fun... Which model of Gemini?

@PlateauNotdg: Plateau Vision Tra
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A04 - @thecontrarian post
- id: `item:ffea944c8800590e89347c5d1def352e`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2064169366707699712-094aedd57e0d9a1163547b3e.jpg`
- type/conf: `personal` / `1.0`
- gist: The post discusses traffic conditions in Bangalore, highlighting the impact of mandatory in-office days on commute times and introducing a tool called traffiCOracle for traffic data analysis.
- tags: ['traffic', 'Bangalore', 'WFH', 'commute', 'data analysis', 'civic accountability', 'open data', 'traffiCOracle', 'infrastructure', 'metro', 'roadworks']
- entities: [{'kind': 'person', 'value': 'Mahesh Shantaram'}, {'kind': 'person', 'value': 'DKShivakumar'}, {'kind': 'person', 'value': 'PCMohanMP'}, {'kind': 'person', 'value': 'pratikredy'}, {'kind': 'person', 'value': 'jramprakash'}, {'kind': 'person', 'value': 'venky_gopalan'}, {'kind': 'person', 'value': 'parim'}, {'kind': 'domain', 'value': 'co.thecontrarian.in'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "Mandatory in-office days, particularly Tuesdays, significantly worsen traffic congestion in Bangalore's IT corridor, as evidenced by traffic data and the traffiCOracle tool.", "content_type": "personal", "domains": ["co.thecontrarian.in"], "evidence_summary": "The post and its comments discuss the severe traffic conditions in Bangalore, especially on Tuesdays, and link to the traffiCOracle website which provides data on trip durations. The author, Mahesh Shantaram, presents this as a civic accountability tool and discusses potential solutions and funding for road infrastructure. Comments suggest adding more routes and express interest in replicating the tool for other cities like Chennai.", "extracted_text": ["Good morning Bangalore! But that's only if your WFH. If you're heading to office anywhere in the IT corridor, you couldn't have picked a worse day. Every one of those peaks is a Tuesday. And last Tuesday particularly was THE WORST. Source: https:// co.thecontrarian.in", "Mahesh Shantaram Of course, rain can only make matters worse, bringing speeds to a painful crawl. But you knew that. So take care, or even better, forward this to the moron who made Tuesdays mandatory in-office and take the day off.", "Mahesh Shantaram How do I know all this without actually suffering the traffic? Read more about my traffic measurement and accountability project based on open data. https:// co.thecontrarian.in/?city=Bangalor e&route=East+Outer+Ring&tod=all&period=3m&mode=improved&theme=gray&bl=9&br=22&zoom=1&aggregation=daily&metric=duration&tt=2026-06-02T14%3A33%3A00.000Z", "Mahesh Shantaram Mahesh Shantaram Replying to @thecontrarian What’s best conversation starter whether you’re early for an office meeting, schmoozing at a party, or stuck in traffic? Well, the traffic, of course! And now there’s an app for it so you can back your daily drudgery with data. Introducing traffiCOracle https:// co.thecontrarian.in", "Ram Prakash J/ രാം / Mahesh, great site man! you should add a route \"Hebbal\" to \"Bellandur\" (until Ecospace) which is basically the backhole.!", "Venkatesh Gopalan WFH is the easy way out, and a Get out of Jail card for the useless authorities... The tougher solution has to be more reliable infra and completing metro work on a war footing , and having good last mile connectivity", "Mahesh Shantaram All the routes are roughly 10km in length. T`
- packet text preview: Good morning Bangalore! But that's only if your WFH. If you're heading to office anywhere in the IT corridor, you couldn't have picked a worse day. Every one of those peaks is a Tuesday. And last Tuesday particularly was THE WORST. Source: https:// co.thecontrarian.in

@thecontrarian: Mahesh Shantaram Of course, rain can only make matters worse, bringing speeds to a painful crawl. But you knew that. So take care, or even better, forward this to the moron who made Tuesdays mandatory in-office and take the day off.

@thecontrarian: Mahesh Shantaram How do I know all this without actually suffering the traffic? Read more about my traffic measurement and accountability project based on open data. https:// co.thecontrarian.in/?city=Bangalor e&route=East+Outer+Ring&tod=all&period=3m&mode=improved&theme=gray&bl=9&br=22&zoom=1&aggregation=daily&metric=duration&tt=2026-06-02T14%3A33%3A00.000Z …

@thecontrarian: Mahesh Shantaram Mahesh Shantaram Replying to @thecontrarian What’s best conversatio
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 24, 'media_ref_count': 1, 'external_ref_count': 3, 'raw_evidence_ref_count': 24, 'nested_comment_count': 10}; media 1, external 3, raw 24

## A05 - @ryanvogel post
- id: `item:c312b418ea3050e4a50378dda099b4e7`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2070119041159540856-f193b307f74235aa066ffc89.jpg`
- type/conf: `thread` / `1.0`
- gist: Ryan Vogel announced that OpenCode is now completely open source, linking to its GitHub repository.
- tags: ['open source', 'AI', 'coding agent', 'software development', 'GitHub', 'announcement']
- entities: [{'kind': 'person', 'value': 'Ryan Vogel'}, {'kind': 'github_repo', 'value': 'anomalyco/opencode'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "OpenCode is now completely open source.", "content_type": "thread", "domains": ["github.com", "t.co"], "key_points": ["OpenCode is now completely open source.", "The project is a coding agent.", "The announcement includes a link to the GitHub repository."], "repos": ["anomalyco/opencode"]}`
- packet text preview: vogel Jun 25 OpenCode is completely open source now! GitHub - anomalyco/opencode: The open source coding agent. From github.com · 10 replies · self_thread, github_repo, link, image
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 21, 'media_ref_count': 2, 'external_ref_count': 2, 'raw_evidence_ref_count': 21, 'nested_comment_count': 10}; media 2, external 2, raw 21

## A06 - @IndianTechGuide post
- id: `item:6f45f4ce4c9655daa735c81b8f9fd1bf`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2062136131043443091-928570d585b6560560e7009a.jpg`
- type/conf: `opinion` / `1.0`
- gist: A discussion on X (formerly Twitter) revolves around the significant fees paid by H-1B visa applicants for expedited processing, with users debating the implications for individuals, the US economy, and India.
- tags: ['H-1B visa', 'US immigration', 'visa processing', 'fees', 'US economy', 'India', 'racism', 'expatriation', 'financial implications', 'government policy']
- entities: [{'kind': 'person', 'value': 'Prakhar Shrigyan'}, {'kind': 'person', 'value': 'Sandeep K'}, {'kind': 'person', 'value': 'Salman Khan'}, {'kind': 'person', 'value': 'Vedvrat'}, {'kind': 'person', 'value': 'Gladiator'}, {'kind': 'person', 'value': 'RDTweets'}, {'kind': 'person', 'value': 'Shah'}, {'kind': 'person', 'value': 'Sarcastic Dasu'}, {'kind': 'person', 'value': 'LivRANA'}, {'kind': 'person', 'value': 'LoneStarWarrior'}, {'kind': 'person', 'value': 'Modi'}, {'kind': 'organization', 'value': 'Indian Tech & Infra'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "Over 2 lakh H-1B applicants paid $100,000 for faster visa processing.", "content_type": "opinion", "domains": [], "evidence_summary": "The post states that over 2 lakh H-1B applicants paid $100,000 for faster visa processing. The comments section discusses the financial implications, potential US government revenue, and the treatment of Indians in the US. The accompanying image visually represents the theme with an Indian passport, US currency, and the US flag.", "extracted_text": ["More than 2 lakh H-1B applicants paid $100,000 for faster visa processing.", "@PrakharShrigyan: Prakhar Is America also taken cue from Indian Sarakari exam where huge money they take in the name of Exam later on those exams get cancelled...", "@sandeepk_75: Sandeep K So US govt. Make 20$ billion dollar with this", "@Salman_2911: Salman Khan $100k per visa to get in a country that's deporting you next quarter. Same money buys you a flat in Pune that pays rent forever.", "@I_am_Vedvrat: Vedvrat Indians are treated like garbage despite having the biggest contribution to the US economy by any ethnic group. They earn higher on average and pay taxes, buy or rent homes, spend in USD and pay idiotic amounts like these for simple visa processes. They're still hated and we", "@EpicTradeDate: Gladiator OMG 200000*$100000 is almost 20 Billion dollars. WTF This alone can crash rupee", "@RamDTweets: RDTweets Companies pay this $100K, not the applicants. And even after investing so much and relocating to the US many still end up facing hate and racism from some sections of society there.", "@ai_with_shah: Shah bro 100k USD is like 85 lakh rupees... who has this much money just for processing fees", "@Hello_Dasu: Sarcastic Dasu Situation of Indians who applied in this category", "@LivRana2020: LivRANA Because of this", "@LoneStar0003: LoneStarWarrior That shows one thing clearly. No matter what the fascist government India says. People are flocking out of India fast. These same hypocrite who are paying 100K, will chant Modi, on their way out into flight & from the US. The US should collect the money and then deport them."], "key_points": ["Over 2 lakh H-1B applicants reportedly paid $100,000 for faster visa processing.", "Commenters compare the US visa system to Indian government exams and question the financial burden.", "Concerns are raised about the amount of money generated by the`
- packet text preview: More than 2 lakh H-1B applicants paid $100,000 for faster visa processing.

@PrakharShrigyan: Prakhar Is America also taken cue from Indian Sarakari exam where huge money they take in the name of Exam later on those exams get cancelled...

@sandeepk_75: Sandeep K So US govt. Make 20$ billion dollar with this

@Salman_2911: Salman Khan $100k per visa to get in a country that's deporting you next quarter. Same money buys you a flat in Pune that pays rent forever.

@I_am_Vedvrat: Vedvrat Indians are treated like garbage despite having the biggest contribution to the US economy by any ethnic group. They earn higher on average and pay taxes, buy or rent homes, spend in USD and pay idiotic amounts like these for simple visa processes. They're still hated and we

@EpicTradeDate: Gladiator OMG 200000*$100000 is almost 20 Billion dollars. WTF This alone can crash rupee

@RamDTweets: RDTweets Companies pay this $100K, not the applicants. And even after investing so much and relocating to the US
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A07 - @EconomyApp post
- id: `item:5351aa4f43395e0ea1f832cc350caf58`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2064781555319665084-e5d39346e05c6e72ecd26c3e.jpg`
- type/conf: `news` / `1.0`
- gist: A Sankey diagram illustrates FIFA's projected revenue streams and spending for the 2023-2026 cycle, totaling $13 billion.
- tags: ['FIFA', 'finance', 'revenue', 'budget', 'sports', 'World Cup', 'economics', 'spending', 'broadcasting rights', 'marketing rights', 'ticketing', 'sponsorships', 'licensing', 'competitions', 'development', 'education', 'governance', 'administration', 'surplus']
- entities: [{'kind': 'organization', 'value': 'FIFA'}, {'kind': 'person', 'value': 'Philip Engberg'}, {'kind': 'person', 'value': 'LapuLapu 2.0'}, {'kind': 'person', 'value': 'Sunnydolly production'}, {'kind': 'person', 'value': 'Vida Vidyangi Patil'}, {'kind': 'person', 'value': 'Ivan Landabaso'}, {'kind': 'person', 'value': 'Chiyonofuji'}, {'kind': 'person', 'value': 'toni'}, {'kind': 'person', 'value': 'Mat3ra@Mat3ra_comAd'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "FIFA projects $13 billion in revenue for the 2023-2026 cycle, with detailed breakdowns of income sources and expenditure categories.", "content_type": "news", "domains": ["appeconomyinsights.com"], "evidence_summary": "The post includes a Sankey diagram and text discussing FIFA's financial projections for 2023-2026. The diagram visually represents revenue streams such as TV broadcasting rights ($5.3B), marketing rights ($3.3B), and ticket sales ($3.6B), totaling $13B. It also shows spending allocations, with the largest portion going to competitions and events ($7.6B), followed by development and education ($3.9B), and governance and administration ($0.9B). Comments discuss the non-profit status, administrative costs, and potential corruption.", "extracted_text": ["The biggest World Cup ever is here! FIFA is a non-profit. It expects to bring in $13 billion for 2023-2026. Here’s where the money actually goes:", "Philip Engberg “Makes money”. The money is going to admin", "Admin is about 7% of FIFA’s planned spending this cycle. The “makes money” side are the revenue streams on the left: TV rights, ticketing, sponsorships, and licensing.", "% of self dealing?", "Not disclosed. Probably not a KPI they want visualized.", "Forgot renting a office space in trump tower that’s empty and never used btw", "I'll start a non profit too, I will keep it Open.....:-)", "awesome!", "where are the bribes, kickbacks and general corruption listed", "Non-profit just means no shareholders get dividends. Executive pay, contracts, and 'development funds'are all expenses. The category tells you less than you think.", "Mat3ra@Mat3ra_comAd Mat3rials 3xplorer. Silicon Carbide (SiC), 4x4x2 supercell. We are a global community of materials scientists and chemists where you will feel at home. In our community you will find interesting news, articles, useful materials! Click \"follow\" and join us! 1503053.2K3.4M"], "key_points": ["FIFA projects $13 billion in revenue for the 2023-2026 cycle.", "Major revenue sources include TV Broadcasting rights ($5.3B), Marketing rights ($3.3B), Hospitality rights & ticket sales ($3.6B), and Licensing rights ($0.4B).", "The largest spending category is Competitions & Events ($7.6B).", "Other significant spending includes Development & Education ($3.9B) and FIFA Governance & Admin ($0.9B).", "A surplus of $0.1B is projected."], "media_descrip`
- packet text preview: The biggest World Cup ever is here! FIFA is a non-profit. It expects to bring in $13 billion for 2023-2026. Here’s where the money actually goes:

@philipengberg: Philip Engberg “Makes money”. The money is going to admin

@EconomyApp: App Economy Insights Admin is about 7% of FIFA’s planned spending this cycle. The “makes money” side are the revenue streams on the left: TV rights, ticketing, sponsorships, and licensing.

@Upper_Nineveh: LapuLapu 2.0 % of self dealing?

@EconomyApp: App Economy Insights Not disclosed. Probably not a KPI they want visualized.

@Sunnydolly8790: Sunnydolly production Forgot renting a office space in trump tower that’s empty and never used btw

@Vidyangi520: Vida Vidyangi Patil I'll start a non profit too, I will keep it Open.....:-)

@IvanLandabaso: Ivan Landabaso awesome!

@borg22: Chiyonofuji where are the bribes, kickbacks and general corruption listed

@tonitrades_: toni Non-profit just means no shareholders get dividends. Executive pay, contracts, and
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A08 - @DavidOndrej1 post
- id: `item:3101001135785bc4bc06a83d6b729e17`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2069435529062498609-29f7e67ccb85b0c0386dca46.jpg`
- type/conf: `tool` / `1.0`
- gist: The post promotes the use of tmux, a terminal multiplexer, as a tool to significantly increase productivity for 'Agentic Engineers', and includes a video demonstration.
- tags: ['tmux', 'terminal multiplexer', 'productivity', 'software', 'developer tools', 'command line', 'agentic engineering', 'video']
- entities: [{'kind': 'person', 'value': 'David Ondrej'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "Using tmux can increase productivity by 10x.", "content_type": "tool", "domains": [], "key_points": ["tmux can increase productivity by 10x.", "The post includes instructions on how to set up tmux.", "tmux is presented as an essential tool for 'Agentic Engineers'.", "A video demonstration is included."], "repos": []}`
- packet text preview: if you're not using tmux yet you're leaving 10x productivity on the table here's how to set it up · 10 replies · self_thread, video_presence
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A09 - @HowToPrompt__ post
- id: `item:b03baba64a1654a0ab5ba01ee33b40c3`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2067176008445513800-70d4865c1f0362f3c68a666f.jpg`
- type/conf: `tool` / `1.0`
- gist: The post announces LEANN, a new vector database that claims to reduce storage by 97% for 60 million text chunks without accuracy loss, running on a laptop without cloud or GPU, and emphasizes privacy and open-source nature.
- tags: ['AI', 'vector database', 'RAG', 'personal AI', 'data compression', 'open-source', 'privacy', 'LLM', 'Claude Code', 'semantic search', 'GitHub Trending']
- entities: [{'kind': 'product', 'value': 'LEANN'}, {'kind': 'person', 'value': 'Gerard Sans'}, {'kind': 'org', 'value': 'Anthropic'}, {'kind': 'product', 'value': 'Claude Code'}, {'kind': 'product', 'value': 'ChatGPT'}, {'kind': 'product', 'value': 'iMessage'}, {'kind': 'product', 'value': 'WeChat'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "LEANN shrinks 60 million text chunks from 201 GB to 6 GB without any loss in accuracy, offering 97% smaller storage, no cloud/GPU requirements, laptop compatibility, and full privacy.", "content_type": "tool", "domains": [], "evidence_summary": "The post text and accompanying image describe LEANN, a vector database that claims significant data compression and performance benefits. Comments discuss the claims, with some expressing skepticism about the methodology and others noting the impressive compression ratio. The image visually reinforces the LEANN brand and its positioning as a trending GitHub repository.", "extracted_text": ["Vector databases are officially cooked This repo shrinks 60 million text chunks from 201 GB to just 6 GB without any loss in accuracy. → 97% smaller storage → No cloud. No GPU. → Runs on a standard laptop → Fully private 100% open-source.", "How To Prompt", "Gerard Sans | Axiom Claude Mythos leak calls for stricter AI regulations: Gerard Sans | Axiom Anthropic’s Safety & Transparency Collapsed: Mythos Leak Hides +1.5K Instructions Jailbreaks hand factory settings to foreign countries. National security crisis. Anthropic public system prompt: Large parts gone. Can AI labs be trusted? Not without regulations. ↓ x.com/gerardsans/sta…", "AI Mastery Guide 201GB down to 6GB with no accuracy loss is insane compression", "captain america Rust or nah", "ybwdaisy Translated from Chinese Show original Looks impressive but I have no clue", "Nomaditsu Should've called it Pied Piper", "Siddharth If it's too good to be true, it ain't true.", "Andi Liu Translated from Chinese Show original Why do so many vector databases all claim that others are doomed? What are the truly real and useful vector databases?", "Saeed Anwar 97% storage reduction without accuracy loss on 60M chunks is the number that needs a proper methodology attached before it changes anyone's architecture decisions. What retrieval benchmark is it holding accuracy on and at what query latency?", "Amey@Amey_AKAdEvery month 24% of your salary goes into PF but 1/4 claims get rejected. - Name mismatch - Employer issues - Pension errors All fixable if caught early. We built an AI tool to audit your PF. Check your PF in 2 mins!Check Your PF Now!From finright.in4232.3K7.1M", "The smallest vector index in the world. RAG Everything with LEANN!", "LEANN is an innovative vector dat`
- packet text preview: Vector databases are officially cooked This repo shrinks 60 million text chunks from 201 GB to just 6 GB without any loss in accuracy. → 97% smaller storage → No cloud. No GPU. → Runs on a standard laptop → Fully private 100% open-source.

@HowToPrompt__: How To Prompt

@gerardsans: Gerard Sans | Axiom Claude Mythos leak calls for stricter AI regulations: Gerard Sans | Axiom Anthropic’s Safety & Transparency Collapsed: Mythos Leak Hides +1.5K Instructions Jailbreaks hand factory settings to foreign countries. National security crisis. Anthropic public system prompt: Large parts gone. Can AI labs be trusted? Not without regulations. ↓ x.com/gerardsans/sta…

@aiseomastery: AI Mastery Guide 201GB down to 6GB with no accuracy loss is insane compression

@sheathinkler: captain america Rust or nah

@ybwdaisy: ybwdaisy Translated from Chinese Show original Looks impressive but I have no clue

@nomaditsu: Nomaditsu Should've called it Pied Piper

@sid_thinketh: Siddharth If it's too good to be
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A10 - @skalskip92 post
- id: `item:8d4e3807ef4d52bba254b2f57538a3fe`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2065185238397899169-1af649f84258a9e0bd81cec4.jpg`
- type/conf: `tool` / `1.0`
- gist: Google DeepMind is collaborating with Palmeiras, a football club, to develop TacticAI, an AI system for simulating field scenarios and predicting play dynamics, with plans to release the code and a related tutorial.
- tags: ['AI', 'football', 'sports analytics', 'simulation', 'prediction', 'DeepMind', 'TacticAI', 'Palmeiras', 'code release', 'tutorial', 'Python', 'machine learning', 'sports technology']
- entities: [{'kind': 'organization', 'value': 'Google DeepMind'}, {'kind': 'organization', 'value': 'Palmeiras'}, {'kind': 'product', 'value': 'TacticAI'}, {'kind': 'domain', 'value': 'youtube.com'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "Google DeepMind is developing an AI system called TacticAI in collaboration with Palmeiras to simulate and predict football game dynamics, with plans to release the code and a related tutorial.", "content_type": "tool", "domains": ["youtube.com"], "evidence_summary": "The post announces a collaboration between Google DeepMind and Palmeiras to develop TacticAI, an AI system for simulating football scenarios and predicting play dynamics. It mentions plans to release the code and refers to a previously released YouTube tutorial on Football AI with Python. Comments discuss the potential applications and challenges of such a system.", "extracted_text": ["looks like we are working on the same thing haha; more soon Google DeepMind GIF We’re teaming up @Palmeiras, the first football club to meaningfully build upon TacticAI: our AI system that can help simulate field scenarios and predict open play dynamics up to 8 seconds in advance.", "we will release the code soon. If you want a head start, check out the football AI tutorial we released last year: youtube.com Football AI Tutorial: From Basics to Advanced Stats with Python Let's build a Football AI system to dig deeper into match stats! We..."], "key_points": ["Google DeepMind is developing TacticAI, an AI system for football.", "TacticAI simulates field scenarios and predicts play dynamics up to 8 seconds in advance.", "Google DeepMind is partnering with Palmeiras, a football club, on this project.", "The code for TacticAI is planned for release soon.", "A tutorial on Football AI with Python was released previously."], "media_descriptions": ["A video showing a football match with overlaid tactical analysis, including player positions, predicted paths, and team formations.", "An inset graphic displays a zoomed-in view of a penalty box area with player positions and tactical zones highlighted."], "media_ocr": ["PASS NETWORK", "Ovsaction", "THORSTEN VOLLMER OHG", "INA QUACK", "ELTEN", "Late", "ELTEN ELTEN ELTEN ELTEN ELTEN ELTEN EITEN", "CIID", "DIE FOHLEN", "#10", "#22", "20", "cok.de/vorsorge AOK Delina reutende reutende reuterde", "TEN ELTEN ELTEN ELTEN ELTEN ELTEN ELTEN ELTEN", "AOKAOK", "#15", "11", "#17", "13", "12", "#21", "reut", "WEU-, GEBRAUCHT-UND JA", "ESWAGEN BÖRSE", "flatex", "flatex", "flatex", "flatex", "flatex", "flatex", "flatex", "SCOUTING FEED", "powered by trackers"], "repos": []}`
- packet text preview: looks like we are working on the same thing haha; more soon Google DeepMind GIF We’re teaming up @Palmeiras, the first football club to meaningfully build upon TacticAI: our AI system that can help simulate field scenarios and predict open play dynamics up to 8 seconds in advance.

@HusbandOfAyn: Frank O'Connor Shit i need this for my sons post-game review. 11 year olds would love this.

@skalskip92: SkalskiP trust me 34 year olds love this too

@skalskip92: SkalskiP we will release the code soon. If you want a head start, check out the football AI tutorial we released last year: youtube.com Football AI Tutorial: From Basics to Advanced Stats with Python Let's build a Football AI system to dig deeper into match stats! We...

@high_byte: high_byte this feels like breaking the laws of physics

@GlosPazura: 𝙶ł𝚘𝚜𝙿𝚊𝚣𝚞𝚛𝚊 Hi Skalski. Do you think your model will be able to predict 8 sec ahead ? I think its very hard even with the most accurate model.

@skalskip92: SkalskiP Sounds pretty hard.
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 18, 'media_ref_count': 1, 'external_ref_count': 1, 'raw_evidence_ref_count': 18, 'nested_comment_count': 10}; media 1, external 1, raw 18

## A11 - @bearlyai post
- id: `item:77cfe2bd171752d88a9f70ec4683367f`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2061147077749719264-75e5bf2cd23c3f40131f5068.jpg`
- type/conf: `personal` / `1.0`
- gist: A user shared a post about a MacBook Touch Bar application that tracks Codex and Claude AI usage, with comments discussing its practicality and an open-source link.
- tags: ['AI', 'coding', 'developer tools', 'MacBook', 'Touch Bar', 'Codex', 'Claude', 'open source', 'productivity', 'software development', 'AI usage tracking']
- entities: [{'kind': 'person', 'value': 'Gregor'}, {'kind': 'person', 'value': 'Louis Enda'}, {'kind': 'person', 'value': 'Sayuj Suresh'}, {'kind': 'person', 'value': 'Abdulmuiz Adeyemo'}, {'kind': 'organization', 'value': 'Bearly AI'}, {'kind': 'organization', 'value': 'best of Star Trek'}, {'kind': 'organization', 'value': 'MixRoute AI'}, {'kind': 'organization', 'value': 'Phantom Flow'}, {'kind': 'product', 'value': 'Codex'}, {'kind': 'product', 'value': 'Claude'}, {'kind': 'product', 'value': 'MacBook Touch Bar'}, {'kind': 'github_repo', 'value': 'narendraio/ClaudeBar'}, {'kind': 'domain', 'value': 'reddit.com'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "A MacBook Touch Bar application has been created to track Codex and Claude AI usage, and it is considered a practical application for the Touch Bar.", "content_type": "personal", "domains": ["reddit.com", "github.com"], "evidence_summary": "The post describes a MacBook Touch Bar application that tracks Codex and Claude AI usage. Comments discuss its utility, with one user providing a GitHub link to an open-source version. The attached image shows the Touch Bar with indicators for Codex and Claude.", "extracted_text": ["Some genius created a Codex and Claude Code tracker on the MacBook touch bar.", "@bearlyai: Bearly AI this is undoubtedly the only practical use case in the touchbar’s history https:// reddit.com/r/vibecoding/s /l52MrSG99A …", "@bestofStarTrek: best of Star Trek Definitely", "@bygregorr: Gregor tried wiring up my touch bar for flutter hot reload shortcuts last year, used it maybe twice before forgetting it existed. is this one actually useful mid-session or mostly a cool screenshot build?", "@ndsnaren: Naren Here’s the open source if you want it GitHub - narendraio/ClaudeBar: A macOS Touch Bar companion for Claude Code — live usage, /usage...", "@classiclouis86: Louis Enda some", "@MixRoute_ai: MixRoute AI This is actually smart.", "@sayujsure: Sayuj Suresh Some genius created an app to use Mac screen + terminal from iPhone to test out the builds on the go", "@fqure: fqure TB ahead of its time as an Agent Bar", "@AbdMuizAdeyemo: Abdulmuiz Adeyemo How the fuck", "Codex PLUS 1h9m", "23% Wk 1d 16h", "9% Claude PRO 659m", "100% 6h 46m", "38% 6h 46m"], "key_points": ["A MacBook Touch Bar application tracks Codex and Claude AI usage.", "The application is considered a practical use case for the Touch Bar.", "An open-source version of the application is available on GitHub.", "There is a discussion about the utility of such an application."], "media_descriptions": ["A close-up view of a MacBook keyboard with the Touch Bar illuminated, showing icons and text related to AI tools like Codex and Claude."], "media_ocr": ["Codex Sh PLUS Th9m 23% Wk 9% Claude Sh 100% 38% 1d 16h PRO 659m 64666 $ % A & * # 4 5 5 6 7 8 9 E R T Y U D F G H J K X C V B NM"], "repos": ["narendraio/ClaudeBar"]}`
- packet text preview: Some genius created a Codex and Claude Code tracker on the MacBook touch bar.

@bearlyai: Bearly AI this is undoubtedly the only practical use case in the touchbar’s history https:// reddit.com/r/vibecoding/s /l52MrSG99A …

@bestofStarTrek: best of Star Trek Definitely

@bygregorr: Gregor tried wiring up my touch bar for flutter hot reload shortcuts last year, used it maybe twice before forgetting it existed. is this one actually useful mid-session or mostly a cool screenshot build?

@ndsnaren: Naren Here’s the open source if you want it GitHub - narendraio/ClaudeBar: A macOS Touch Bar companion for Claude Code — live usage, /usage...

@classiclouis86: Louis Enda some

@MixRoute_ai: MixRoute AI This is actually smart.

@sayujsure: Sayuj Suresh Some genius created an app to use Mac screen + terminal from iPhone to test out the builds on the go

@fqure: fqure TB ahead of its time as an Agent Bar

@AbdMuizAdeyemo: Abdulmuiz Adeyemo How the fuck

@getphantomflowA: Phantom Flow@getphantomfl
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 18, 'media_ref_count': 1, 'external_ref_count': 1, 'raw_evidence_ref_count': 18, 'nested_comment_count': 10}; media 1, external 1, raw 18

## A12 - @danielhanchen post
- id: `item:206a00f46c05570ca6aa63ac8724bf28`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2070751700626076109-274e483d3d6c22ee50583dfc.jpg`
- type/conf: `news` / `1.0`
- gist: DeepSeek has released DSpark, a new speculative decoding method for V4 Flash & Pro models, achieving a 51% throughput increase to 400%.
- tags: ['AI', 'Machine Learning', 'Deep Learning', 'Speculative Decoding', 'LLMs', 'DeepSeek', 'DSpark', 'V4 Flash', 'V4 Pro', 'Throughput', 'Performance', 'Research', 'Technology', 'Open Source', 'GitHub', 'Hugging Face']
- entities: [{'kind': 'organization', 'value': 'DeepSeek'}, {'kind': 'product', 'value': 'DSpark'}, {'kind': 'product', 'value': 'V4 Flash'}, {'kind': 'product', 'value': 'V4 Pro'}, {'kind': 'person', 'value': 'Daniel Han'}, {'kind': 'github_repo', 'value': 'deepseek-ai/De'}, {'kind': 'domain', 'value': 'github.com'}, {'kind': 'domain', 'value': 'huggingface.co'}, {'kind': 'domain', 'value': 't.co'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "DeepSeek's DSpark speculative decoding method achieves a 51% increase in throughput, reaching 400% on V4 Flash & Pro models.", "content_type": "news", "domains": ["github.com", "huggingface.co", "t.co"], "key_points": ["DeepSeek released DSpark, a new speculative decoding method.", "DSpark boosts throughput by 51% to 400% for V4 Flash & Pro models.", "The method is detailed in a paper and associated GitHub repository.", "Performance comparisons are shown against other models like Eagle3 and DFlash."], "repos": ["deepseek-ai/De"]}`
- packet text preview: Daniel Han 3h DeepSeek just released DSpark for V4 Flash & Pro, a new speculative decoding method boosting throughput by 51% to 400%! DS also showed DSpark work... · 10 replies · self_thread, github_repo, link, image
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 31, 'media_ref_count': 2, 'external_ref_count': 5, 'raw_evidence_ref_count': 31, 'nested_comment_count': 10}; media 2, external 5, raw 31

## A13 - @tom_doerr post
- id: `item:e8c41b65b156520182d0e2d05989b6e4`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2059790519811600695-78843ef66e44fbbb9821d648.png`
- type/conf: `tool` / `1.0`
- gist: A GitHub repository 'ghost-ai' is presented, which generates system architecture diagrams from natural language, accompanied by a tutorial on JavaScript Mastery.
- tags: ['AI', 'system architecture', 'diagram generation', 'natural language processing', 'GitHub', 'developer tools', 'software engineering', 'tutorial', 'Next.js', 'TypeScript', 'Tailwind CSS', 'Prisma', 'PostgreSQL', 'Clerk', 'Trigger.dev', 'Liveblocks', 'Coderabbit', 'JavaScript Mastery', 'YouTube']
- entities: [{'kind': 'github_repo', 'value': 'adrianhajdin/ghost-ai'}, {'kind': 'domain', 'value': 'github.com'}, {'kind': 'person', 'value': 'adrianhajdin'}, {'kind': 'product', 'value': 'JavaScript Mastery'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The 'ghost-ai' GitHub repository can generate system architecture diagrams from natural language.", "content_type": "tool", "domains": ["github.com"], "evidence_summary": "The post explicitly states 'Generates system architecture diagrams from natural language' and links to the 'ghost-ai' GitHub repository. The accompanying image visually represents system architecture concepts. The metadata confirms the presence of a GitHub repository link.", "extracted_text": ["Generates system architecture diagrams from natural language https:// github.com/adrianhajdin/g host-ai …", "AI-Powered Collaborative System Architect", "Build this project step by step with our detailed tutorial on JavaScript Mastery YouTube. Join the JSM family!", "Table of Contents", "Introduction", "Tech Stack", "Features", "Quick Start", "Assets", "More"], "key_points": ["The post highlights the 'ghost-ai' GitHub repository.", "This tool generates system architecture diagrams from natural language.", "It is presented as a practical resource for engineers.", "A tutorial on JavaScript Mastery is available for building the project.", "The project utilizes technologies like Next.js, TypeScript, and Tailwind CSS."], "media_descriptions": ["A banner image with the text 'SENIOR DEVS BUILD LIKE THIS' and a diagram illustrating system architecture with labels like 'AI Copilot' and 'Real-Time App'."], "media_ocr": ["README", "SENIOR DEVS", "BUILD LIKE THIS", "NEXT.JS", "TYPESCRIPT", "TAILWIND CSS", "SHADCN/UI", "PRISMA", "POSTGRESQL", "CLERK", "TRIGGER.DEV", "LIVEBLOCKS", "CODERABBIT", "AI Copilot", "Real-Time App", "AI-Powered Collaborative System Architect", "Table of Contents", "Introduction", "Tech Stack", "Features", "Quick Start", "Assets", "More"], "repos": ["adrianhajdin/ghost-ai"]}`
- packet text preview: Generates system architecture diagrams from natural language https:// github.com/adrianhajdin/g host-ai …

@DanKornas: Dan Kornas AI system design interviews are messy. This repo gives you a map. AI System Design Guide is a practical GitHub reference for engineers preparing for AI system design interviews and building production AI systems. It helps you avoid random tutorial-hopping by organizing the path

@marlene_zw: Marlene Mhangami I am getting some offers from finance people to teach them python after this went viral! Still waiting for a research lab to offer me a $100million so I can work for 2 years and retire Jouhatsu | AI Influence Operator Translated from French A senior AI engineer at Microsoft just revealed how Microsoft's teams create AI agents with Anthropic. 34 minutes of free workshop, directly from the Microsoft team. Watch the workshop. Bookmark it Opus 4.7 + over 1,400 MCP tools already ready to use. You connect Claude to

@mdancho84: Matt Dancho (Business Science) U
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 13, 'media_ref_count': 1, 'external_ref_count': 1, 'raw_evidence_ref_count': 13, 'nested_comment_count': 5}; media 1, external 1, raw 13

## A14 - @theo post
- id: `item:14a282f9d6505a4386513b6ca4143394`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/screenshots/2067814095349510569.png`
- type/conf: `personal` / `1.0`
- gist: The user Theo is discussing the '/goal' loop implementation in a tool, with various users commenting on its effectiveness and usability.
- tags: ['AI', 'LLM', 'loop implementation', 'tooling', 'user experience', 'AI development', 'AI agents', 'prompt engineering']
- entities: [{'kind': 'person', 'value': 'Theo'}, {'kind': 'organization', 'value': 't3dotchat'}, {'kind': 'organization', 'value': 'X Corp.'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The '/goal' loop implementation is considered one of the worst.", "content_type": "personal", "domains": ["generaltranslation.com"], "evidence_summary": "The post text states that '/goal' might be one of the worst loop implementations. Comments from other users discuss their experiences with this feature, with some agreeing it has issues and others offering workarounds. The author's profile indicates they are a developer and investor.", "extracted_text": ["I think \"/goal\" might be one of the worst loop implementations", "Sherlock Jun 19 Different harnesses implement it very differently though There's also a bit of a variance in how intuitive the UX behind loops might be for various people", "Yonis D. 20h It just doesn’t know when to stop", "vladusatii_ 19h Yeah it is quite clearly just a token waster.", "Wade Watts 19h It depends. Give it guidance and go big.", "leila _∞ ♡ 16h ive found a very fucky way to get it to work better by asking it in the plan to create goals to invoke after each part (roughly along those lines) , but yeah… they can do better", "Zac 12h Bro Opus straight up told me /goal mode doesn't exist lmao. I'm like nah pal, look up the mf anthropic docs & it's like \"oops hehe u right \"", "TwoFiveOne 7h Explain like I’m 5: why aren’t normal prompts by default not behaving like /goal? Like what, I’m telling you what to do, you get it wrong, so I need to type /goal <same shit>", "Joshua Sargent 4h I've been using it constantly and now I don't want to use any other harness. I tell it to build a detailed, unambiguous plan for what I want, it spits out the plan, then `/goal complete the plan`. Longe...", "Avinash Kumar 1h I feel bad for the trapped agent when using goal", "General Translation@generaltxnAdTranslate your product in real time with just a single componentFrom generaltranslation.com1784854K18M", "Theo - t3.gg", "@theo", "Full time CEO @t3dotchat. Part time YouTuber, investor, and developer"], "key_points": ["The post discusses the '/goal' loop implementation, with the author considering it one of the worst.", "Comments highlight varied user experiences with the '/goal' feature, including issues with it not knowing when to stop or being a 'token waster'.", "Some users suggest workarounds or express frustration with its current state.", "The author, Theo, is described as a full-time CEO of @t3dotchat, a YouTuber, investor, a`
- packet text preview: I think "/goal" might be one of the worst loop implementations · 10 replies · image
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A15 - @mattshumer_ post
- id: `item:58b4fb9afd5a5a98bd181406788a0cf1`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2067308452028789107-7fcddde0b1bafee05508435b.jpg`
- type/conf: `tool` / `1.0`
- gist: Matt Shumer showcases a prototype of a 3D game called 'WorldHopper' built with Fable, which dynamically generates itself by integrating a child's learning needs with their interests, utilizing ThreeJS for world generation and GPT-Realtime-2 for interactive elements.
- tags: ['AI', 'game development', 'education', 'generative AI', '3D graphics', 'Fable', 'ThreeJS', 'GPT-Realtime-2', 'Alpha School', 'prototype', 'interactive learning', 'gamification', 'edtech', 'software demo', 'open source', 'LLMs']
- entities: [{'kind': 'person', 'value': 'Matt Shumer'}, {'kind': 'product', 'value': 'Claude Fable 5'}, {'kind': 'product', 'value': 'WorldHopper'}, {'kind': 'product', 'value': 'Fable'}, {'kind': 'product', 'value': 'ThreeJS'}, {'kind': 'product', 'value': 'GPT-Realtime-2'}, {'kind': 'organization', 'value': 'Alpha School'}, {'kind': 'product', 'value': 'GLM 5.2'}, {'kind': 'organization', 'value': 'yoodli'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "A prototype 3D game called 'WorldHopper' has been developed using Fable, ThreeJS, and GPT-Realtime-2, which dynamically generates its content to personalize learning for children.", "content_type": "tool", "domains": [], "evidence_summary": "The post describes a demo of a 3D game called 'WorldHopper' built with Fable, ThreeJS, and GPT-Realtime-2. The game dynamically generates itself, integrating learning needs with user interests. It's a prototype developed in two days. The discussion also touches upon the potential of open-source AI versus proprietary models.", "extracted_text": ["While we wait for Claude Fable 5 to come back, here's another wild demo I built for Alpha School. A 3D game that generates itself on the fly, fusing what a kid has to learn with what they're actually into. Just the first prototype, done in two days with Fable. (sound on!)", "Under the hood, Fable generates the world with ThreeJS, and GPT-Realtime-2 lets the kid answer out loud, ask questions, etc. As you can see, there are still small issues and paper-cuts throughout (it's a POC!), but the possibility of what this could become is absolutely insane!", "Inference, yes, but the game itself actually runs in-browser, on cheap hardware.", "Assuming you saw the latest open source drop: GLM 5.2 I have a question for you. Will open source eventually become the best at everything? Does that mean that the LLMs actually have little value long term and all the value lives in the energy providers, infrastructure players,", "Never say never, but I'm highly skeptical. OSS *will* eventually be good enough for 99% of consumer tasks, but the highest-value tasks will require the most powerful models."], "key_points": ["Matt Shumer developed a 3D game prototype called 'WorldHopper' in two days using Fable.", "The game dynamically generates itself, merging learning objectives with a child's interests.", "It uses ThreeJS for world generation and GPT-Realtime-2 for interactive voice-based features.", "The game runs in-browser on cheap hardware, with inference being the primary cost.", "Discussion on the future of open-source AI and its value compared to proprietary models."], "media_descriptions": ["A screenshot from a 3D game showing a space-themed environment with numerous colorful planets and celestial bodies. The title 'WorldHopper' is prominently displayed in the center.", "The game feat`
- packet text preview: While we wait for Claude Fable 5 to come back, here's another wild demo I built for Alpha School. A 3D game that generates itself on the fly, fusing what a kid has to learn with what they're actually into. Just the first prototype, done in two days with Fable. (sound on!)

@mattshumer_: Matt Shumer Under the hood, Fable generates the world with ThreeJS, and GPT-Realtime-2 lets the kid answer out loud, ask questions, etc. As you can see, there are still small issues and paper-cuts throughout (it's a POC!), but the possibility of what this could become is absolutely insane!

@solomonneas: Solomon Neas Feels like so long ago... looks good!

@mattshumer_: Matt Shumer yep... thx!

@mostlyaboutai: Sup* This looks supremely good!

@sharanjhangiani: sharan woah ur at alpha school?! so so cool, they were one of my customers while at yoodli, incredible team there

@mattshumer_: Matt Shumer Yep! They're amazing

@renoirvieira: RV that must be extremely expensive to run

@mattshumer_: Matt Shumer
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A16 - @sharbel post
- id: `item:3ba2efaa711153c397e26b486aa6a5e8`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2069017829731377518-36fcd1049db7496f45205aaa.jpg`
- type/conf: `tool` / `1.0`
- gist: The post announces 'Open Notebook', an open-source, privacy-focused, local alternative to Google's Notebook LM, highlighting its features and offering a Discord server and website.
- tags: ['AI', 'open source', 'notebook', 'local', 'privacy', 'alternative', 'Google', 'Discord', 'website', 'Super Intelligence', 'AlphaGo', 'ASI-Arch', 'self-play', 'synthetic evaluation', 'architecture search', 'meta-learning', 'automated analysis']
- entities: [{'kind': 'product', 'value': 'Open Notebook'}, {'kind': 'product', 'value': "Google's Notebook LM"}, {'kind': 'platform', 'value': 'Discord'}, {'kind': 'concept', 'value': 'Super Intelligence'}, {'kind': 'product', 'value': 'AlphaGo'}, {'kind': 'product', 'value': 'ASI-Arch'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "Open Notebook is a private, multi-model, 100% local, full-featured alternative to Notebook LM.", "content_type": "tool", "domains": [], "key_points": ["Open Notebook is an open-source, privacy-focused, local alternative to Google's Notebook LM.", "It offers features like Super Intelligence, AI Generated notes, and a chat interface.", "The project has a Discord server for community interaction and a website for more information.", "The post mentions concepts like AlphaGo's learning and ASI-Arch, highlighting advanced AI capabilities.", "It emphasizes local operation and potential for systematic learning and meta-learning."], "repos": []}`
- packet text preview: Google NotebookLM Plus costs $19.99/month. Locked to Google's models. Your research. Your ideas. Your thinking process. All of it sitting on Google's infrastruc... · 9 replies · image, video_presence
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 9}; media 1, external 0, raw 15

## A17 - @mustafasuleyman post
- id: `item:0fbfb30861a6571d944cf93f71f94abf`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2061880164498428188-6331678f0f6f8efbc04e33eb.jpg`
- type/conf: `news` / `1.0`
- gist: Microsoft announced seven new MAI models, including MAI-Thinking-1 for reasoning and SWE tasks, with a focus on user control and efficiency.
- tags: ['AI', 'Microsoft', 'Machine Learning', 'LLM', 'Model Release', 'Artificial Intelligence', 'Technology', 'Software Engineering', 'Reasoning', 'Efficiency', 'Custom Silicon', 'OpenAI', 'Copilot', 'Azure', 'VS Code', 'Frontier Tuning', 'SWE-Bench', 'MAIA', 'MAI-Thinking-1', 'MAI-Image-2.5', 'MAI-Image-2.5 Flash', 'MAI-Transcribe-1.5', 'MAI-Voice-2', 'MAI-Voice-2 Flash', 'MAI-Code-1-Flash']
- entities: [{'kind': 'person', 'value': 'Mustafa Suleyman'}, {'kind': 'org', 'value': 'Microsoft'}, {'kind': 'org', 'value': 'Google'}, {'kind': 'org', 'value': 'OpenAI'}, {'kind': 'product', 'value': 'MAI-Thinking-1'}, {'kind': 'product', 'value': 'MAI-Image-2.5'}, {'kind': 'product', 'value': 'MAI-Image-2.5 Flash'}, {'kind': 'product', 'value': 'MAI-Transcribe-1.5'}, {'kind': 'product', 'value': 'MAI-Thinking-1'}, {'kind': 'product', 'value': 'MAI-Voice-2'}, {'kind': 'product', 'value': 'MAI-Voice-2 Flash'}, {'kind': 'product', 'value': 'MAI-Code-1-Flash'}, {'kind': 'product', 'value': 'Copilot'}, {'kind': 'product', 'value': 'Azure'}, {'kind': 'product', 'value': 'VS Code'}, {'kind': 'domain', 'value': 'runvigil.ai'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "Microsoft has launched seven new MAI models, including MAI-Thinking-1, designed for enhanced reasoning and SWE tasks, aiming for user control and frontier AI capabilities.", "content_type": "news", "domains": ["runvigil.ai"], "evidence_summary": "The post announces the release of seven new MAI models by Microsoft, highlighting MAI-Thinking-1 for its reasoning and SWE capabilities. Comments discuss the competitive landscape, model efficiency (e.g., MAI-Code-1-Flash), and Microsoft's strategy of controlling the AI stack from silicon to distribution. One comment also links to a founding page for Vigil AI.", "extracted_text": ["Super excited to announce seven new world-class MAI models today. They represent what we consider a new era in AI designed to keep you in control and on the frontier. First is our text foundation model, MAI-Thinking-1, exceptionally strong on reasoning and SWE tasks.", "nickster microsoft is hitting records i think even google did not announce 7 models at once =) congrats guys, hope all of them will be competitive looking for our ai hosts' opinion on it they are covering microsoft build live right now here are some points from hour 1", "Tech Super excited stuff. Excited to see how MAI continues to stack up (and outperform? ) current SOTA models", "Victor | Structural Alpha i've been burned enough times by 'exceptionally strong on reasoning' that my first move is always the same. give it a leetcode hard from 2019 and watch it hallucinate a library that doesn't exist. the chip story is more interesting than the model story here.", "Machine Learning Street Talk Interesting", "Ahmer Sultan definitely good to see more models, raises the competition, hence the overall quality of AI at our disposal. got a question: If Microsoft has been working in partnership with OpenAI, why did they have to build their own models? Are these built on top of OpenAI's models? Just", "Canopy Wave 53% on SWE-Bench Pro with MAI-Code-1-Flash at just 5B params is wild. The efficiency story here might be even more important than the raw benchmarks.", "Safe BLAST Army Microsoft building their own silicon and tuning models on top of it is the right move, 30% better performance per dollar is not a small gap.", "Jef DerwAIl Fine-tuning a closed-source model improves performance. It's not ownership. Your fine-tuned checkpoint lives at the provider's discretion an`
- packet text preview: Super excited to announce seven new world-class MAI models today. They represent what we consider a new era in AI designed to keep you in control and on the frontier. First is our text foundation model, MAI-Thinking-1, exceptionally strong on reasoning and SWE tasks. - It’s a

@n1ckstr3: nickster microsoft is hitting records i think even google did not announce 7 models at once =) congrats guys, hope all of them will be competitive looking for our ai hosts' opinion on it they are covering microsoft build live right now here are some points from hour 1

@tech_bag_: Tech Super excited stuff. Excited to see how MAI continues to stack up (and outperform? ) current SOTA models

@MarginOfAlpha: Victor | Structural Alpha i've been burned enough times by 'exceptionally strong on reasoning' that my first move is always the same. give it a leetcode hard from 2019 and watch it hallucinate a library that doesn't exist. the chip story is more interesting than the model story here.

@MLStreetTalk: M
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A18 - @bluntbrain post
- id: `item:fe397d6550c253999f7d4bfc1fa3335c`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2060988762243617230-b81f72630bdee9b0e51985b5.jpg`
- type/conf: `tool` / `1.0`
- gist: The post introduces 'code-review-graph', a tool designed to reduce AI coding assistant token usage by creating a structural map of code, thereby optimizing review processes and significantly cutting down token bills.
- tags: ['AI', 'coding assistant', 'code review', 'token optimization', 'GitHub', 'LLM', 'Claude Code', 'Cursor', 'Copilot', 'Tree-sitter', 'SQLite', 'blast radius', 'OSS', 'Python', 'static analysis', 'knowledge graph', 'graphrag', 'incremental', 'AI coding']
- entities: [{'kind': 'person', 'value': 'ishan'}, {'kind': 'person', 'value': 'Biks'}, {'kind': 'person', 'value': 'Badri'}, {'kind': 'person', 'value': 'Vivek Chavan'}, {'kind': 'person', 'value': 'Harkirat Singh'}, {'kind': 'person', 'value': 'Chaitanya Bajpai'}, {'kind': 'person', 'value': 'anuj'}, {'kind': 'person', 'value': 'Jack Rankin MP'}, {'kind': 'github_repo', 'value': 'tirth8205/code-review-graph'}, {'kind': 'product', 'value': 'Claude Code'}, {'kind': 'product', 'value': 'Cursor'}, {'kind': 'product', 'value': 'Codex'}, {'kind': 'product', 'value': 'Copilot'}, {'kind': 'product', 'value': 'Windsurf'}, {'kind': 'product', 'value': 'Gemini'}, {'kind': 'product', 'value': 'Anthropic'}, {'kind': 'product', 'value': 'OpenAI'}, {'kind': 'org', 'value': 'zerithstudio'}, {'kind': 'org', 'value': 'HeyHomieAI'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "code-review-graph reduces AI coding assistant token bills by fixing the issue of re-reading entire repos on every review, using a structural map that updates in <2s and results in 38x-528x fewer tokens per question with 100% impact recall.", "content_type": "tool", "domains": ["github.com"], "evidence_summary": "The post text and accompanying image clearly explain the problem of high token costs in AI code reviews due to full codebase reads. It then introduces 'code-review-graph' as a solution, detailing its mechanism (Tree-sitter graph, blast radius) and presenting quantitative results (token reduction, impact recall, update speed) from real OSS repos. The GitHub repository link is provided for further details.", "extracted_text": ["how to reduce your bill by 38 times? your AI coding assistant is re-reading half your repo on every review, that’s where the token bill comes from. code-review-graph fixes it with a structural map of your code that updates in <2s.", "It parses your repo into a Tree-sitter graph: functions, classes, calls, imports, tests and stores it in local SQLite. When a file changes, it traces the blast radius: every caller, dependent, and test that could break. Your AI reads only those.", "Numbers from 6 real OSS repos: • 38x–528x fewer tokens per question • 100% impact recall • <2s incremental updates on a 2,900-file project • Works with Claude Code, Cursor, Codex, Copilot, Windsurf via MCP.", "open source repo here: GitHub - tirth8205/code-review-graph: Local-first code intelligence graph for MCP and CLI. Builds a...", "The Token Problem", "Without Graph", "Claude Code", "reads entire codebase", "Entire Codebase", "125,022 tokens", "Impact detection: unknown", "With Graph", "Claude Code", "queries graph", "Graph", "blast radius", "Minimal Review Set", "1,986 tokens", "100% recall on impact detection", "71.4x fewer tokens. 100% impact recall (flask)"], "key_points": ["AI coding assistants re-read entire repos, leading to high token bills.", "code-review-graph uses a Tree-sitter graph to map code structure.", "This structural map allows AI to read only relevant parts (blast radius), reducing token usage.", "Reductions of 38x-528x fewer tokens per question are reported.", "100% impact recall is maintained.", "Incremental updates take less than 2 seconds.", "The tool works with various AI models and platforms (Claude Code, Cursor, `
- packet text preview: how to reduce your bill by 38 times? your AI coding assistant is re-reading half your repo on every review, that’s where the token bill comes from. code-review-graph fixes it with a structural map of your code that updates in <2s.

@bluntbrain: ishan It parses your repo into a Tree-sitter graph: functions, classes, calls, imports, tests and stores it in local SQLite. When a file changes, it traces the blast radius: every caller, dependent, and test that could break. Your AI reads only those.

@bluntbrain: ishan Numbers from 6 real OSS repos: • 38x–528x fewer tokens per question • 100% impact recall • <2s incremental updates on a 2,900-file project • Works with Claude Code, Cursor, Codex, Copilot, Windsurf via MCP. open source repo here: GitHub - tirth8205/code-review-graph: Local-first code intelligence graph for MCP and CLI. Builds a...

@HeyHomieAI: Biks (@HeyHomieAI) Damnn I'll try it

@bluntbrain: ishan

@visha19430: Badri Will try it for sure

@devloperVivek: Vivek Chavan Any revi
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 18, 'media_ref_count': 1, 'external_ref_count': 1, 'raw_evidence_ref_count': 18, 'nested_comment_count': 10}; media 1, external 1, raw 18

## A19 - @DataChaz post
- id: `item:9ed237b5b3ae547d96b0815fe2b0586b`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2067155552539701468-79c8f4ac4deea3ce850474b6.jpg`
- type/conf: `tool` / `1.0`
- gist: A new object detection model called LocateAnything is introduced, claiming to be approximately 10x faster by optimizing coordinate prediction.
- tags: ['AI', 'object detection', 'computer vision', 'machine learning', 'speed optimization', 'coordinates', 'visual grounding', 'deep learning', 'research', 'manufacturing', 'automation', 'Nvidia', 'GitHub', 'NVlabs', 'Eagle']
- entities: [{'kind': 'person', 'value': 'Charly Wargnier'}, {'kind': 'person', 'value': 'Winston'}, {'kind': 'person', 'value': 'Asher Crowe'}, {'kind': 'person', 'value': 'Kevin'}, {'kind': 'person', 'value': 'Stevie Clear'}, {'kind': 'person', 'value': 'David Branca'}, {'kind': 'organization', 'value': 'Nvidia'}, {'kind': 'organization', 'value': 'NVlabs'}, {'kind': 'product', 'value': 'LocateAnything'}, {'kind': 'product', 'value': 'Eagle'}, {'kind': 'github_repo', 'value': 'NVlabs/Eagle'}, {'kind': 'domain', 'value': 'github.com'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "LocateAnything makes object detection approximately 10x faster by optimizing coordinate prediction.", "content_type": "tool", "domains": ["github.com"], "evidence_summary": "The post announces the release of LocateAnything, a tool that claims to achieve ~10x speedup in object detection by changing how coordinates are predicted. Comments discuss its potential applications in manufacturing and its performance on real-world scenes. The associated GitHub repository 'NVlabs/Eagle' is linked.", "extracted_text": ["just dropped LocateAnything, making object detection ~10x faster by fixing one core bottleneck: How the model writes coordinates. Standard AI models do visual grounding the slow way. They predict coordinates piece by piece: Token 1, Token 2, Token 3, Token 4 etc.", "@DataChaz: Charly Wargnier Repo → https:// github.com/NVlabs/Eagle/t ree/main/Embodied …", "@alphabatcher: Alpha Batcher Nvidia makes new updates every day LocateAnything great example of this", "@DataChaz: Charly Wargnier exactly!", "@ChurchillWw: Winston Applying vision to mass manufacturing of parts and bulk components has always been a huge challenge. Tools like this are a real step forward.", "@ashercrw: Asher Crowe Genuinely curious whether the speedup holds on cluttered real-world scenes or if it only shines on tidy benchmark zebras", "@kcjr82: Kevin I tried this on HF It’s dope", "@aiseomastery: AI Mastery Guide 10x faster just by predicting all coordinates at once instead of one by one, smart fix", "@Stevie_Clear: Stevie Clear You missed a great opportunity to use the term translational invariance…for shame", "@MrFiberNet: David Branca By. \"Standard AI models\" you mean standard L/VLMs. Standard AI models for a task like this are the OG type of AI models, and they can do this at a fraction of the latency on consumer hardware. Nvidia cooked for VLMs tho"], "key_points": ["LocateAnything is a new object detection model.", "It claims to be ~10x faster than standard AI models.", "The speed improvement comes from fixing a core bottleneck in how models write coordinates.", "Standard models predict coordinates piece by piece, while LocateAnything predicts them all at once.", "The associated GitHub repository is NVlabs/Eagle.", "The tool is relevant for applications like mass manufacturing of parts."], "media_descriptions": ["A video showing an automated sorting or processing lin`
- packet text preview: just dropped LocateAnything, making object detection ~10x faster by fixing one core bottleneck: How the model writes coordinates. Standard AI models do visual grounding the slow way. They predict coordinates piece by piece: Token 1, Token 2, Token 3, Token 4 etc.

@DataChaz: Charly Wargnier Repo → https:// github.com/NVlabs/Eagle/t ree/main/Embodied …

@alphabatcher: Alpha Batcher Nvidia makes new updates every day LocateAnything great example of this

@DataChaz: Charly Wargnier exactly!

@ChurchillWw: Winston Applying vision to mass manufacturing of parts and bulk components has always been a huge challenge. Tools like this are a real step forward.

@ashercrw: Asher Crowe Genuinely curious whether the speedup holds on cluttered real-world scenes or if it only shines on tidy benchmark zebras

@kcjr82: Kevin I tried this on HF It’s dope

@aiseomastery: AI Mastery Guide 10x faster just by predicting all coordinates at once instead of one by one, smart fix

@Stevie_Clear: Stevie Clear You
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 18, 'media_ref_count': 1, 'external_ref_count': 1, 'raw_evidence_ref_count': 18, 'nested_comment_count': 10}; media 1, external 1, raw 18

## A20 - @MengTo post
- id: `item:64a09cf96d545794a9c30349bd50ffc6`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2063907419919647180-5ff4363c09cea440d46fdf16.jpg`
- type/conf: `thread` / `1.0`
- gist: A user is discussing a new plugin for Codex that allows iOS development within the app, including viewing and testing iOS apps, SwiftUl previews, and hot reloading edits.
- tags: ['iOS development', 'Codex', 'SwiftUI', 'plugin', 'developer tools', 'AI', 'simulator', 'hot reload']
- entities: [{'kind': 'person', 'value': 'Ilia Pisarenko'}, {'kind': 'person', 'value': 'frederik'}, {'kind': 'person', 'value': 'Matteo Bonomelli'}, {'kind': 'person', 'value': 'ChillKufi'}, {'kind': 'person', 'value': 'Mark Christian'}, {'kind': 'organization', 'value': 'OpenAI'}, {'kind': 'product', 'value': 'Codex'}, {'kind': 'product', 'value': 'SwiftUI'}, {'kind': 'github_repo', 'value': 'EvanBacon/serv'}, {'kind': 'github_repo', 'value': 'getsentry/Snap'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The new iOS simulator plugin for Codex significantly simplifies iOS development by allowing in-app viewing, testing, and hot reloading of SwiftUl previews.", "content_type": "thread", "domains": ["openai.com"], "evidence_summary": "The post and its comments discuss a new plugin for Codex that integrates an iOS simulator, enabling developers to view and test iOS apps, SwiftUl previews, and perform hot reloads. Users share their experiences, with some highlighting its time-saving benefits and others mentioning potential performance concerns like battery drain and Mac overheating. The functionality is confirmed to be Mac-specific. The post also links to two open-source projects related to this development.", "extracted_text": ["Insane to see the iOS simulator in Codex. iOS dev is about to get way easier with this plugin.", "Happens to me when i leave claude working handsfree I come back to 15 open simulators And a mac running so hot it could roast the whole planet", "Gotta reboot Codex almost every day.", "Installed this yesterday. Such a time saver", "Codex becoming an all-in-one app faster than people making apps", "Thank you Meng To for the video, nice thank!", "I hope we'll be able to use this without a prompt soon!", "is this only for mac users?", "Yes the iOS simulator only works on the Mac", "it burns too much battery btw", "So far so good for me. Not significant impact.", "Serve-sim powers the streaming simulator by @Baconbrix github.com/EvanBacon/serv...", "SnapshotPreviews extracts SwiftUl previews by @sentry github.com/getsentry/Snap..."], "key_points": ["The Build iOS Apps plugin for Codex enables viewing and testing iOS apps.", "It supports SwiftUl previews and hot reload edits.", "Users are discussing the ease of use and potential performance impacts (battery drain, Mac heat).", "The iOS simulator functionality is Mac-specific.", "OpenAI is releasing new tools for developers."], "media_descriptions": ["A video demonstrating the iOS simulator within Codex, showing an in-app browser, SwiftUl previews, and hot reload functionality."], "media_ocr": [], "repos": ["EvanBacon/serv", "getsentry/Snap"]}`
- packet text preview: Insane to see the iOS simulator in Codex. iOS dev is about to get way easier with this plugin.

@iliahq: Ilia Pisarenko Happens to me when i leave claude working handsfree I come back to 15 open simulators And a mac running so hot it could roast the whole planet

@MengTo: Meng To Gotta reboot Codex almost every day.

@froessell: ✌︎ frederik ✌︎ Installed this yesterday. Such a time saver

@MengTo: Meng To Codex becoming an all-in-one app faster than people making apps

@matteobonomelli: Matteo Bonomelli Thank you Meng To for the video, nice thank!

@MengTo: Meng To I hope we'll be able to use this without a prompt soon!

@Chillkufi: ChillKufi is this only for mac users?

@MengTo: Meng To Yes the iOS simulator only works on the Mac

@mericksters: Mark Christian it burns too much battery btw

@MengTo: Meng To So far so good for me. Not significant impact.
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A21 - @Michael_J_Black post
- id: `item:ab8e63742ee05bc58d90ffa03c50b3c8`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2067342601511141875-941c291243cf2133646d81b7.jpg`
- type/conf: `tool` / `1.0`
- gist: Epic Games has released the MetaHuman Animator Markerless Motion Capture (MCC) Plugin for Unreal Engine 5.8, allowing users to capture 3D body, face, and hand motion from video without suits or markers, available for free download.
- tags: ['Unreal Engine', 'MetaHuman Animator', 'Markerless Motion Capture', 'MCC Plugin', '3D Motion Capture', 'Video to 3D', 'Game Development', 'Animation', 'Digital Humans', 'Free Plugin', 'UE 5.8', 'Facial Capture', 'Body Capture', 'Hand Capture', 'Virtual Production', 'Real-time Animation', 'Motion Capture Technology', 'Epic Games', 'Fab.com']
- entities: [{'kind': 'product', 'value': 'MetaHuman Animator Markerless Motion Capture (MCC) Plugin'}, {'kind': 'software', 'value': 'Unreal Engine 5.8'}, {'kind': 'person', 'value': 'Michael Black'}, {'kind': 'organization', 'value': 'Epic Games'}, {'kind': 'domain', 'value': 'fab.com'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The MetaHuman Animator Markerless Motion Capture (MCC) Plugin is now live in Unreal Engine 5.8 and is available for free download.", "content_type": "tool", "domains": ["fab.com", "epic.gm"], "evidence_summary": "The post announces the release of the MetaHuman Animator Markerless Motion Capture (MCC) Plugin for Unreal Engine 5.8, detailing its functionality to capture 3D motion from video without markers. It provides download links and discusses its availability and technical limitations (e.g., MacOS performance). Comments include questions about documentation, world coordinates, and MacOS support, with the author responding to these queries.", "extracted_text": ["The MetaHuman Animator Markerless Motion Capture (MCC) Plugin is now live in Unreal Engine 5.8. It takes a video and captures the 3D motion of the body, face, and hands. You can download it for free from http:// FAB.com: https:// fab.com/listings/4095b 8e0-3eff-44f1-acb4-cb40b99228b9 … This release is a dream Unreal Engine Drive characters’ bodies, faces, and more from regular video with the MetaHuman Animator Markerless Motion Capture plugin on @Fab. No suits or markers needed!: https:// epic.gm/metahuman-mark erless-motion-plugin …", "Toby VirtualFilmer V exciting Michael! Yes I wondered if it would output world coordinates in output (so we could run it a second time for a second person in same scene) but I’m guessing not :) :)", "MR3D-Dev /this is fantastic. Do we have documentation on it?", "Brandon Powers A very exciting step for the accessibility of mocap! It will help more (our mocap plugin for choreographers) users get to work. Could we find you for a quick demo at Unreal Fest?", "Michael Black Happy to meet. Maybe tomorrow morning at the metahuman booth.", "Michael Black Yes, the motions are in global coordinate system. I can’t guarantee that two separate captures will just work without any alignment but try it and let me know", "Nicolas Keller That’s amazing - congrats!! :)", "Joshua Johnson I knew this would be worth the wait.", "Tongkat Ali Girl When will it be available for MacOS?", "Michael Black Technically, it should run on MacOS but it will use the CPU. This makes it very very slow. I’d love to have it supported on Mac and Linux but can’t promise when this might happen.", "AIMagic hands capture is very good, body not that good enough in my tests, not the 1st . body slidi`
- packet text preview: The MetaHuman Animator Markerless Motion Capture (MCC) Plugin is now live in Unreal Engine 5.8. It takes a video and captures the 3D motion of the body, face, and hands. You can download it for free from http:// FAB.com: https:// fab.com/listings/4095b 8e0-3eff-44f1-acb4-cb40b99228b9 … This release is a dream Unreal Engine Drive characters’ bodies, faces, and more from regular video with the MetaHuman Animator Markerless Motion Capture plugin on @Fab. No suits or markers needed!: https:// epic.gm/metahuman-mark erless-motion-plugin …

@virtualfilmer: Toby VirtualFilmer V exciting Michael! Yes I wondered if it would output world coordinates in output (so we could run it a second time for a second person in same scene) but I’m guessing not :) :)

@MR3Dev: MR3D-Dev /this is fantastic. Do we have documentation on it?

@bpowtweets: Brandon Powers A very exciting step for the accessibility of mocap! It will help more (our mocap plugin for choreographers) users get to work. Could we find you
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 16, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 16, 'nested_comment_count': 10}; media 1, external 0, raw 16

## A22 - @ruben_kostard post
- id: `item:1ed1a61aac955133a364ac9eab928d57`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2058324009280770476-ee620b3ebea315639443caf8.jpg`
- type/conf: `personal` / `1.0`
- gist: A user shared a video and image of an electric toothbrush designed by GPT-5.5 in ForgeCAD, sparking a discussion about AI's capabilities in product design and business models.
- tags: ['AI', 'GPT-5.5', 'Codex', 'ForgeCAD', '3D modeling', 'product design', 'CAD', 'electric toothbrush', 'AI-generated', 'innovation', 'business model', 'AI capabilities', 'developer workflow', 'parametric design', 'inspection tools', 'iterations', 'manufacturing', 'prototyping', 'AI in design', 'future of design', 'X post', 'discussion', 'user-generated content', 'visual media', 'video', 'image']
- entities: [{'kind': 'person', 'value': 'Ruben Kostandyan'}, {'kind': 'product', 'value': 'GPT-5.5'}, {'kind': 'product', 'value': 'Codex'}, {'kind': 'product', 'value': 'ForgeCAD'}, {'kind': 'domain', 'value': 'forgecad.io'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "AI models like GPT-5.5 are capable of generating complex 3D designs for physical products in CAD software, potentially revolutionizing product development.", "content_type": "personal", "domains": ["forgecad.io"], "evidence_summary": "The post includes a video and image of an electric toothbrush designed by GPT-5.5 in ForgeCAD, along with a discussion thread where users comment on the AI's capabilities, the design process, and the potential business implications. The author, Ruben Kostandyan, confirms the AI's role and the iterative design process.", "extracted_text": ["GPT-5.5 in Codex made an Electric Toothbrush in ForgeCAD. Incredible!", "@ruben_kostard: Ruben Kostandyan WIP inspection image from Codex", "@repkord: Pooch Well, it looks like it got a lot of essential internals but clearly it still lacks awareness of what sticking something with a lot of sharp corners in your mouth is going to feel like.", "@ruben_kostard: Ruben Kostandyan lol yeah", "@earthtojake: Jake Fitzgerald this is awesome", "@AppleseedLahpm4: Appleseed How many prompt iterations? That is very impressive btw", "@ruben_kostard: Ruben Kostandyan 3 iterations. Had made this a week ago, but now have a lot better inspections ready, so asked it to iterate with them", "@adelbucetta: Adel Bucetta that's cute, but the real question is what kind of business model can sustain generating custom toothbrushes for everyone who tries a prompt. still waiting to see the first profitable use case beyond novelty", "@getintorch: Powered by AI GPT-5.5 designed electric toothbrush in ForgeCAD who even draws anymore? CAD just became prompting, right?", "@aiseomastery: AI Mastery Guide AI designing physical products in CAD software is the part people are sleeping on", "@hanzholdinworth: Cannot Beblank impressive. my codex 5.5 struggles to replicate a simple building make things line up in forgecad while you are getting detailed electronics. what's the workflow you are using?", "@PeterM17911: Xplorer the one Parody account Completely invented by AI, without any Template, just word prompt?", "@GorkaCesium: Gorka Cesium does it support dxf file import and extrusion?", "@ruben_kostard: Ruben Kostandyan SVG import yet, dxf import not yet. What’s your use case?", "@ruben_kostard: Ruben Kostandyan Not even much of word prompt, mostly the model chose what to do. Just told it to make electric toothbrush.",`
- packet text preview: GPT-5.5 in Codex made an Electric Toothbrush in ForgeCAD. Incredible!

@ruben_kostard: Ruben Kostandyan WIP inspection image from Codex

@repkord: Pooch Well, it looks like it got a lot of essential internals but clearly it still lacks awareness of what sticking something with a lot of sharp corners in your mouth is going to feel like.

@ruben_kostard: Ruben Kostandyan lol yeah

@earthtojake: Jake Fitzgerald this is awesome

@AppleseedLahpm4: Appleseed How many prompt iterations? That is very impressive btw

@ruben_kostard: Ruben Kostandyan 3 iterations. Had made this a week ago, but now have a lot better inspections ready, so asked it to iterate with them

@adelbucetta: Adel Bucetta that's cute, but the real question is what kind of business model can sustain generating custom toothbrushes for everyone who tries a prompt. still waiting to see the first profitable use case beyond novelty

@getintorch: Powered by AI GPT-5.5 designed electric toothbrush in ForgeCAD who even draws anymore
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 50, 'media_ref_count': 2, 'external_ref_count': 1, 'raw_evidence_ref_count': 50, 'nested_comment_count': 40}; media 2, external 1, raw 50

## A23 - @IlirAliu_ post
- id: `item:0d2c89f0c26954778c764e0e848fb361`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2070568712264929475-f78f53c0671b3bfa8ee193ea.jpg`
- type/conf: `tool` / `1.0`
- gist: A post discusses an open-source, real-time camera-based 3D scene reconstruction system that achieves approximately 20 FPS.
- tags: ['3D reconstruction', 'computer vision', 'real-time processing', 'open source', 'camera', 'scene reconstruction', 'streaming', 'SLAM', 'robotics', 'AI']
- entities: [{'kind': 'person', 'value': 'Ilir Aliu'}]
- fields keys: ['claim', 'content_type', 'domains', 'key_points', 'repos']
- fields: `{"claim": "A single camera can be used for real-time, open-source 3D scene reconstruction at approximately 20 FPS, outperforming LiDAR in some aspects.", "content_type": "tool", "domains": [], "key_points": ["Open-source system for real-time 3D scene reconstruction.", "Utilizes a single camera, eliminating the need for LiDAR.", "Achieves approximately 20 FPS for live reconstruction.", "Generates a streaming 3D model."], "repos": []}`
- packet text preview: Ilir Aliu 15h Forget lidar. One single camera. Runs in real time & is open source: A streaming 3D model that reconstructs scenes live, at ~20 FPS, over long seq... · 10 replies · video_presence
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15

## A24 - @OpenAIDevs post
- id: `item:af48fc6d96b5596ba71413ad65127037`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2062599291479478275-0abec84c81b70381fef89ae6.jpg`
- type/conf: `tool` / `1.0`
- gist: OpenAI Developers announced an updated Build iOS Apps plugin for Codex, which allows users to view, test, and hot reload iOS apps within Codex, potentially reducing loading times and improving developer productivity.
- tags: ['iOS development', 'Codex', 'AI', 'developer tools', 'hot reload', 'SwiftUI', 'plugin', 'productivity', 'simulator', 'open source', 'GitHub', 'AI agents', 'WWDC', 'Apple', 'messaging infrastructure', 'code generation', 'system context']
- entities: [{'kind': 'organization', 'value': 'OpenAI Developers'}, {'kind': 'product', 'value': 'Codex'}, {'kind': 'product', 'value': 'Build iOS Apps plugin'}, {'kind': 'product', 'value': 'Serve-sim'}, {'kind': 'github_repo', 'value': 'EvanBacon/serve-sim'}, {'kind': 'product', 'value': 'SnapshotPreviews'}, {'kind': 'github_repo', 'value': 'getsentry/SnapshotPreviews'}, {'kind': 'product', 'value': 'baguette'}, {'kind': 'github_repo', 'value': 'tddworks/baguette'}, {'kind': 'product', 'value': 'poke ai agent'}, {'kind': 'product', 'value': 'mira'}, {'kind': 'product', 'value': 'Bito'}, {'kind': 'product', 'value': 'AI Architect'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The updated Build iOS Apps plugin for Codex allows users to view, test, and hot reload iOS apps within Codex, leading to significant reductions in loading times and improved developer productivity.", "content_type": "tool", "domains": ["github.com"], "evidence_summary": "The post details an updated Build iOS Apps plugin for Codex that integrates iOS app development directly into the Codex environment, enabling features like in-app browser testing, SwiftUI previews, and hot reloading. Comments from users indicate a substantial reduction in loading times (45-55%) and highlight the potential for increased developer productivity. The post also references supporting open-source projects on GitHub, such as EvanBacon/serve-sim and getsentry/SnapshotPreviews, and discusses broader implications for AI agents on iOS platforms.", "extracted_text": ["More of the iOS app loop, now inside Codex. The Build iOS Apps plugin lets Codex view and test your iOS app in the in-app browser, open SwiftUI previews, and hot reload edits without leaving Codex.\n\n@OpenAIDevs: OpenAI Developers Shoutout to the open source projects behind this: • Serve-sim powers the streaming simulator by https:// github.com/EvanBacon/serv e-sim … • SnapshotPreviews extracts SwiftUI previews by https:// github.com/getsentry/Snap shotPreviews … GitHub - EvanBacon/serve-sim: The `npx serve` of Apple Simulators.\n\n@jskoiz: saburo saburo First pass with the updated Build iOS Apps plugin yielded 45% & 55% reduction in loading times. x.com/OpenAIDevs/sta…\n\n@lexrus: Lex Tang I think this one is better: GitHub - tddworks/baguette: Headless iOS Simulator manager/farm + host-side input injection for iOS...\n\n@daptonai: Dapton AI Xcode, simulator, AI tool, back to Xcode. That loop alone kills more iOS dev productivity than slow compile times ever did. Hot reload inside Codex without touching the simulator is the kind of thing that sounds small and saves 2 hours a day. The best workflow improvements are\n\n@just_the_max: Max Rabinov btw i think we will see codex on iOS after WWDC, like poke ai agent thehype. is apple about to open its messaging infrastructure to ai agents? our ai host mira spotted the signal: the first ai agent just landed on apple messages for business. it's called poke (@interaction) – a text-based ai assistant already live on sms, telegram, and whatsapp with over\n\n@BitoHQAdCodin`
- packet text preview: More of the iOS app loop, now inside Codex. The Build iOS Apps plugin lets Codex view and test your iOS app in the in-app browser, open SwiftUI previews, and hot reload edits without leaving Codex.

@OpenAIDevs: OpenAI Developers Shoutout to the open source projects behind this: • Serve-sim powers the streaming simulator by https:// github.com/EvanBacon/serv e-sim … • SnapshotPreviews extracts SwiftUI previews by https:// github.com/getsentry/Snap shotPreviews … GitHub - EvanBacon/serve-sim: The `npx serve` of Apple Simulators.

@jskoiz: saburo saburo First pass with the updated Build iOS Apps plugin yielded 45% & 55% reduction in loading times. x.com/OpenAIDevs/sta…

@lexrus: Lex Tang I think this one is better: GitHub - tddworks/baguette: Headless iOS Simulator manager/farm + host-side input injection for iOS...

@daptonai: Dapton AI Xcode, simulator, AI tool, back to Xcode. That loop alone kills more iOS dev productivity than slow compile times ever did. Hot reload inside Codex with
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 20, 'media_ref_count': 1, 'external_ref_count': 3, 'raw_evidence_ref_count': 20, 'nested_comment_count': 6}; media 1, external 3, raw 20

## A25 - @MelihKarakelle post
- id: `item:14a55a7642975a0cbea53fe4d52d1516`
- media: `/Users/p/Desktop/suite/data/children/x/runtime/media/2064395792345907512-6cde3f7e1308b5d1373c7b63.jpg`
- type/conf: `personal` / `1.0`
- gist: The user describes a project where an old phone is connected to a Raspberry Pi via ADB to automate posting photos to Instagram, bypassing API restrictions. The system also includes a Telegram bot for control and notifications.
- tags: ['raspberry pi', 'android automation', 'adb', 'python', 'instagram', 'telegram bot', 'developer tools', 'api workaround', 'crypto', 'btc', 'bnb', 'zec']
- entities: [{'kind': 'person', 'value': 'Melih Karakelle'}, {'kind': 'person', 'value': 'Cem'}, {'kind': 'person', 'value': 'Öge'}, {'kind': 'person', 'value': 'godsonde'}, {'kind': 'person', 'value': 'Genç Yatırımcı'}]
- fields keys: ['claim', 'content_type', 'domains', 'evidence_summary', 'extracted_text', 'key_points', 'media_descriptions', 'media_ocr', 'repos']
- fields: `{"claim": "The user has created a system using a Raspberry Pi and an old phone to automate Instagram posts, bypassing API restrictions, and has integrated a Telegram bot for control.", "content_type": "personal", "domains": [], "evidence_summary": "The user's post details a project involving a Raspberry Pi, an old phone, and ADB to automate Instagram posts. Comments discuss the technical implementation, comparing it to headless browsers and discussing ban risks. The user also mentions adding a Telegram bot for control and notifications, and a BTC Alarm system running on the phone.", "extracted_text": ["Translated from Turkish Show original I hooked up my old phone to a Raspberry Pi and turned it into a bot that posts my photo tweets to Instagram. It can now mimic everything you can do with a phone. Shoutout to Elon for making the Twitter API paid.", "Translated from Turkish Show original You need to write a macro, but isn't that right? I mean, you need to mimic the touches exactly one-on-one?", "Translated from Turkish Show original It connects via ADB and uses the phone directly with code. At that moment, it uses all the objects on the screen just like using the screen—object names, content, positions, clicks, and everything— but it sees them like viewing object IDs in HTML code. I wrote it in Python and", "Translated from Turkish Show original Hahahaah if you'd blasted out a headless browser, bro, it'd be solid, this turned out really manual", "Translated from Turkish Show original They spot it and hit you with a brutal ban on the account that's active at the time. No limits with this, no worries.", "Translated from Turkish Show original Last night, I added a Telegram Bot to the system. Now I can send commands to the Raspberry Pi from Telegram and receive system errors as instant notifications.", "Translated from Turkish Show original Hocam, is a making-of video coming?", "No, just developer mode enabled", "Translated from Turkish Show original Won't come. No time. Continuing with another project.", "Translated from Turkish Show original it's currently running on this phone BTC Alarm BNB leads the market with a 17.8% gain, while ZEC faces a 4.7% decline. $BTC trades at $62,569, showing minimal movement over the last 24 hours. #Crypto"], "key_points": ["An old phone is connected to a Raspberry Pi using ADB to automate Instagram photo posts.", "The system mi`
- packet text preview: Translated from Turkish Show original I hooked up my old phone to a Raspberry Pi and turned it into a bot that posts my photo tweets to Instagram. It can now mimic everything you can do with a phone. Shoutout to Elon for making the Twitter API paid.

@borcuyoktur84: Cem Translated from Turkish Show original You need to write a macro, but isn't that right? I mean, you need to mimic the touches exactly one-on-one?

@MelihKarakelle: Melih Karakelle Translated from Turkish Show original It connects via ADB and uses the phone directly with code. At that moment, it uses all the objects on the screen just like using the screen—object names, content, positions, clicks, and everything— but it sees them like viewing object IDs in HTML code. I wrote it in Python and

@dinsizhayvan: Öge Translated from Turkish Show original Hahahaah if you'd blasted out a headless browser, bro, it'd be solid, this turned out really manual

@MelihKarakelle: Melih Karakelle Translated from Turkish Show original They
- packet counts: {'logical_item_count': 1, 'child_evidence_rows': 15, 'media_ref_count': 1, 'external_ref_count': 0, 'raw_evidence_ref_count': 15, 'nested_comment_count': 10}; media 1, external 0, raw 15
