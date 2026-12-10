# Qiro scripted speech set

Speak naturally, without adding personal details. Keep the text exactly as
written where possible. Each row is a separate take; set the sample ID and tags
from the table before recording. Categories intentionally overlap.

| ID | Language | Size/category | Script | Expected meaning / output guidance |
|---|---|---|---|---|
| en-s-01 | English | short, clean | The package arrives tomorrow morning. | Preserve tomorrow morning. |
| en-s-02 | English | short, clean | Please save the final version. | Preserve final version. |
| en-s-03 | English | short, clean | The blue folder is on my desk. | Preserve blue folder and desk. |
| en-s-04 | English | short, clean | Call the office after lunch. | Preserve after lunch. |
| en-s-05 | English | short, clean | We can review the notes today. | Preserve today. |
| en-m-01 | English | medium, clean | Move the design review to Thursday afternoon and invite the product team. | Preserve day, time, and invitees. |
| en-m-02 | English | medium, filler | Um, I think we should send the updated invoice before the end of the day. | Remove filler; preserve deadline. |
| en-m-03 | English | medium, repetition | We need to compare the first draft, the first draft, with the new version. | Remove accidental repeated phrase. |
| en-m-04 | English | medium, number correction | Order 10 chairs, no, make that 12 chairs for the meeting room. | Correct quantity to 12. |
| en-m-05 | English | medium, time correction | The call is at 10 PM, no no, 12 PM tomorrow. | Correct time to 12 PM tomorrow. |
| en-l-01 | English | long, clean | On Monday morning, review the support tickets from last week, group them by urgency, and send the three highest priority issues to the engineering team before noon. | Preserve sequence, count, recipient, and deadline. |
| en-l-02 | English | long, self-correction | Draft a note saying the launch is on the 14th. Actually, change that to the 16th, and ask the design team to send the revised screenshots by 3 PM. | Keep 16th and 3 PM; remove retracted date. |
| en-l-03 | English | long, clean | Before the workshop begins, check that the conference room has twelve chairs, two working screens, printed agendas, and water for everyone, then message the organizer when everything is ready. | Preserve checklist, quantities, and final action. |
| en-l-04 | English | long, filler, repetition | Uh, after we finish reviewing the customer feedback, summarize the three most common problems, remove any repeated examples, and share the summary with the support team before Friday afternoon. | Remove filler; preserve count, team, deadline. |
| en-l-05 | English | long, number and time correction | Schedule the training for 10 AM on June 12, no, June 14 at 11 AM, and tell the regional managers to join ten minutes early. | Final date June 14, 11 AM; managers join early. |
| hi-s-01 | Hindi | short, clean | आज शाम सात बजे मुझे याद दिलाना। | Reminder at 7 PM this evening. |
| hi-s-02 | Hindi | short, clean | कृपया खिड़की बंद कर दो। | Ask to close the window. |
| hi-s-03 | Hindi | short, clean | कल सुबह डॉक्टर से बात करनी है। | Talk to doctor tomorrow morning. |
| hi-s-04 | Hindi | short, clean | यह फ़ाइल सीमा को भेज दो। | Send file to Seema. |
| hi-s-05 | Hindi | short, number correction | दस नहीं, बारह कॉपी प्रिंट करना। | Print 12 copies. |
| hi-m-01 | Hindi | medium, clean | कल दोपहर टीम के साथ नई योजना पर चर्चा करनी है और उसके बाद रिपोर्ट भेजनी है। | Discuss new plan with team tomorrow afternoon; send report after. |
| hi-m-02 | Hindi | medium, time correction | मीटिंग शाम दस बजे नहीं, रात बारह बजे होगी। | Meeting is at 12 AM, not 10 PM. |
| hi-m-03 | Hindi | medium, self-correction | पहले सोमवार को जाना था, नहीं, अब मंगलवार को जाना है। | Travel Tuesday, not Monday. |
| hi-m-04 | Hindi | medium, filler | उम, मुझे लगता है कि हमें आज ही ग्राहक को जवाब देना चाहिए। | Remove filler; reply to customer today. |
| hi-m-05 | Hindi | medium, repetition | यह वाला दस्तावेज़, यह वाला दस्तावेज़, कल भेज देना। | Send this document tomorrow; remove repetition. |
| hx-s-01 | Hinglish | short, clean | Kal subah mujhe station jaana hai. | Go to station tomorrow morning. |
| hx-s-02 | Hinglish | short, clean | Please woh blue file mujhe bhej do. | Send the blue file. |
| hx-s-03 | Hinglish | short, clean | Aaj meeting thodi late start hogi. | Meeting starts a little late today. |
| hx-s-04 | Hinglish | short, number correction | Ten nahi, twelve copies print karna. | Print 12 copies. |
| hx-s-05 | Hinglish | short, filler | Umm, abhi report ko team ke saath share karo. | Remove filler; share report with team now. |
| hx-m-01 | Hinglish | medium, clean | Kal afternoon client ke saath project timeline review karni hai. | Review project timeline with client tomorrow afternoon. |
| hx-m-02 | Hinglish | medium, time correction | Call ten PM par hai, no no, twelve PM tomorrow. | Call is at 12 PM tomorrow. |
| hx-m-03 | Hinglish | medium, self-correction | Pehle Pune jaana tha, actually Mumbai jaana hai Friday ko. | Go to Mumbai Friday, not Pune. |
| hx-m-04 | Hinglish | medium, repetition | Please final final document ko Riya ko send kar dena. | Send final document to Riya; assess whether repetition is intentional. |
| hx-m-05 | Hinglish | medium, mixed | Aaj nahi, kal morning mein vendor ko updated estimate bhejna. | Send updated estimate to vendor tomorrow morning. |

## Recording labels

Use these tags in the environment before each sample:

- `QIRO_BENCHMARK_SAMPLE_ID`: ID above, unique for every take.
- `QIRO_BENCHMARK_LANGUAGE`: `english`, `hindi`, or `hinglish`.
- `QIRO_BENCHMARK_CATEGORY`: use `short`, `medium`, or `long`, and append
  behavior tags with `+`, for example `medium+number_correction`. Tags must
  not contain spaces.

The capture instructions are in `README.md`. Do not put expected or recognized
speech in trace files. Record quality reviews separately under `expected/`.
